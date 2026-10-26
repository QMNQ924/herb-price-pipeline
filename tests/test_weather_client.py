import json
import traceback
from datetime import date, datetime, timedelta, timezone
from email.utils import format_datetime

import httpx
import pytest

from herb_price_pipeline.external.models import ProductionArea
from herb_price_pipeline.external.weather_client import (
    ENDPOINT,
    POWER_PARAMETERS,
    NasaPowerClient,
    WeatherFetchError,
    WeatherRateLimitExceeded,
)


AREA = ProductionArea(
    area_id="gansu-dingxi-minxian",
    province="甘肃省",
    city="定西市",
    county="岷县",
    region_code="621126",
    latitude=34.438,
    longitude=104.039,
    coordinate_system="WGS84",
    coordinate_source_url="https://example.org/coordinates/minxian",
    coordinate_retrieved_at=date(2026, 10, 16),
    weight=1.0,
    mapping_precision="county",
    mapping_basis="公开产区资料",
    source_url="https://example.org/areas/minxian",
)
NOW = datetime(2026, 10, 22, 8, 30, tzinfo=timezone.utc)


def _client_for(handler, *, delays=None, clock=lambda: NOW):
    return NasaPowerClient(
        transport=httpx.MockTransport(handler),
        sleeper=(delays.append if delays is not None else lambda _: None),
        clock=clock,
    )


def _assert_private_error(error, raw: bytes, *secrets: str) -> None:
    assert error.raw_bytes == raw
    rendered = (str(error), repr(error), "".join(traceback.format_exception(error)))
    for value in rendered:
        assert repr(raw) not in value
        for secret in secrets:
            assert secret not in value


def test_fetch_sends_exact_power_query_and_preserves_raw_response() -> None:
    seen = []
    raw = b'{"properties":{"parameter":{}}}'

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=raw)

    with _client_for(handler) as client:
        result = client.fetch(AREA, date(2026, 1, 2), date(2026, 1, 31))

    request = seen[0]
    assert request.method == "GET"
    assert f"{request.url.scheme}://{request.url.host}{request.url.path}" == ENDPOINT
    assert dict(request.url.params) == {
        "community": "AG",
        "format": "JSON",
        "time-standard": "LST",
        "start": "20260102",
        "end": "20260131",
        "latitude": "34.43800",
        "longitude": "104.03900",
        "parameters": ",".join(POWER_PARAMETERS),
    }
    assert result.raw_bytes == raw
    assert result.payload == json.loads(raw)
    assert result.fetched_at == NOW
    assert result.fetched_at.tzinfo is timezone.utc
    assert result.request_url == str(request.url)


def test_reversed_date_range_is_rejected_without_request() -> None:
    seen = []
    with _client_for(lambda request: seen.append(request) or httpx.Response(200, json={})) as client:
        with pytest.raises(ValueError, match="start_date.*end_date"):
            client.fetch(AREA, date(2026, 2, 1), date(2026, 1, 31))
    assert seen == []


def test_transport_error_retries_then_succeeds() -> None:
    attempts = []
    delays = []

    def handler(request: httpx.Request) -> httpx.Response:
        attempts.append(request)
        if len(attempts) == 1:
            raise httpx.ConnectError("PRIVATE_TRANSPORT_DETAIL", request=request)
        return httpx.Response(200, json={})

    with _client_for(handler, delays=delays) as client:
        assert client.fetch(AREA, date(2026, 1, 1), date(2026, 1, 1)).payload == {}
    assert len(attempts) == 2
    assert delays == [2]


def test_decoding_error_during_send_retries_four_times_privately() -> None:
    attempts = []
    delays = []

    def handler(request: httpx.Request) -> httpx.Response:
        attempts.append(request)
        return httpx.Response(
            200,
            headers={"Content-Encoding": "gzip"},
            content=b"PRIVATE_BROKEN_GZIP",
        )

    with _client_for(handler, delays=delays) as client:
        with pytest.raises(WeatherFetchError) as caught:
            client.fetch(AREA, date(2026, 1, 1), date(2026, 1, 1))
    assert len(attempts) == 4
    assert delays == [2, 5, 10]
    assert caught.value.raw_bytes is None
    rendered = "".join(traceback.format_exception(caught.value))
    assert "PRIVATE_BROKEN_GZIP" not in rendered
    assert "latitude=" not in rendered
    assert "longitude=" not in rendered


def test_decoding_error_while_reading_content_retries_four_times_privately() -> None:
    class BrokenContentResponse(httpx.Response):
        @property
        def content(self) -> bytes:
            raise httpx.DecodingError("PRIVATE_CONTENT_DECODER_DETAIL", request=self.request)

    class ContentDecodingClient(httpx.Client):
        def __init__(self) -> None:
            super().__init__(transport=httpx.MockTransport(lambda _: httpx.Response(500)))
            self.attempts = 0

        def send(self, request, **kwargs):
            self.attempts += 1
            return BrokenContentResponse(200, request=request, content=b"unused")

    external = ContentDecodingClient()
    delays = []
    try:
        with NasaPowerClient(client=external, sleeper=delays.append, clock=lambda: NOW) as client:
            with pytest.raises(WeatherFetchError) as caught:
                client.fetch(AREA, date(2026, 1, 1), date(2026, 1, 1))
        assert external.attempts == 4
        assert delays == [2, 5, 10]
        assert caught.value.raw_bytes is None
        rendered = "".join(traceback.format_exception(caught.value))
        assert "PRIVATE_CONTENT_DECODER_DETAIL" not in rendered
        assert "latitude=" not in rendered
        assert "longitude=" not in rendered
    finally:
        external.close()


def test_numeric_retry_after_is_capped_then_succeeds() -> None:
    attempts = []
    delays = []

    def handler(request: httpx.Request) -> httpx.Response:
        attempts.append(request)
        if len(attempts) == 1:
            return httpx.Response(429, headers={"Retry-After": "120"}, content=b"private")
        return httpx.Response(200, json={})

    with _client_for(handler, delays=delays) as client:
        client.fetch(AREA, date(2026, 1, 1), date(2026, 1, 1))
    assert len(attempts) == 2
    assert delays == [60]


@pytest.mark.parametrize(
    "retry_after",
    [
        None,
        "invalid",
        "-1",
        "1.5",
        "Thu, 22 Oct 2026 08:31:00",
        "Thu, 22 Oct 2026 16:31:00 +0800",
    ],
)
def test_non_numeric_retry_after_uses_backoff(retry_after: str | None) -> None:
    attempts = []
    delays = []

    def handler(request: httpx.Request) -> httpx.Response:
        attempts.append(request)
        if len(attempts) < 4:
            headers = {} if retry_after is None else {"Retry-After": retry_after}
            return httpx.Response(429, headers=headers)
        return httpx.Response(200, json={})

    with _client_for(handler, delays=delays) as client:
        client.fetch(AREA, date(2026, 1, 1), date(2026, 1, 1))
    assert delays == [2, 5, 10]


@pytest.mark.parametrize(
    ("offset", "expected_delay"),
    [(timedelta(seconds=30), 30), (timedelta(seconds=90), 60), (timedelta(days=-1), 0)],
)
def test_http_date_retry_after_uses_utc_clock_with_cap(
    offset: timedelta, expected_delay: float
) -> None:
    attempts = []
    delays = []
    retry_after = format_datetime(NOW + offset, usegmt=True)

    def handler(request: httpx.Request) -> httpx.Response:
        attempts.append(request)
        if len(attempts) == 1:
            return httpx.Response(429, headers={"Retry-After": retry_after})
        return httpx.Response(200, json={})

    with _client_for(handler, delays=delays, clock=lambda: NOW) as client:
        result = client.fetch(AREA, date(2026, 1, 1), date(2026, 1, 1))
    assert delays == [expected_delay]
    assert result.fetched_at == NOW


def test_fifth_attempt_is_never_made_and_terminal_5xx_is_private() -> None:
    attempts = []
    delays = []
    raw = b"PRIVATE_BODY_SENTINEL"

    def handler(request: httpx.Request) -> httpx.Response:
        attempts.append(request)
        return httpx.Response(503, content=raw)

    with _client_for(handler, delays=delays) as client:
        with pytest.raises(WeatherFetchError) as caught:
            client.fetch(AREA, date(2026, 1, 1), date(2026, 1, 1))
    assert len(attempts) == 4
    assert delays == [2, 5, 10]
    _assert_private_error(caught.value, raw, "PRIVATE_BODY_SENTINEL", "latitude=", "longitude=")


def test_exhausted_rate_limit_raises_dedicated_private_error() -> None:
    attempts = []
    raw = b"PRIVATE_RATE_LIMIT_BODY"

    def handler(request: httpx.Request) -> httpx.Response:
        attempts.append(request)
        return httpx.Response(429, headers={"Retry-After": "0"}, content=raw)

    with _client_for(handler) as client:
        with pytest.raises(WeatherRateLimitExceeded) as caught:
            client.fetch(AREA, date(2026, 1, 1), date(2026, 1, 1))
    assert len(attempts) == 4
    _assert_private_error(caught.value, raw, "PRIVATE_RATE_LIMIT_BODY", "latitude=", "longitude=")


def test_non_429_client_error_is_not_retried() -> None:
    attempts = []
    delays = []

    def handler(request: httpx.Request) -> httpx.Response:
        attempts.append(request)
        return httpx.Response(400, content=b"PRIVATE_BAD_REQUEST")

    with _client_for(handler, delays=delays) as client:
        with pytest.raises(WeatherFetchError) as caught:
            client.fetch(AREA, date(2026, 1, 1), date(2026, 1, 1))
    assert len(attempts) == 1
    assert delays == []
    _assert_private_error(caught.value, b"PRIVATE_BAD_REQUEST", "PRIVATE_BAD_REQUEST", "latitude=")


def test_redirect_is_not_followed_and_is_rejected_immediately() -> None:
    attempts = []
    raw = b"PRIVATE_REDIRECT_BODY"

    def handler(request: httpx.Request) -> httpx.Response:
        attempts.append(request)
        return httpx.Response(
            302,
            headers={"Location": "https://private.example/redirect-target"},
            content=raw,
        )

    with _client_for(handler) as client:
        with pytest.raises(WeatherFetchError, match="302") as caught:
            client.fetch(AREA, date(2026, 1, 1), date(2026, 1, 1))
    assert len(attempts) == 1
    _assert_private_error(
        caught.value,
        raw,
        "PRIVATE_REDIRECT_BODY",
        "private.example",
        "latitude=",
        "longitude=",
    )


@pytest.mark.parametrize("raw,match", [(b"not-json PRIVATE_JSON", "JSON"), (b"[]", "root")])
def test_invalid_json_response_preserves_bytes_without_disclosure(raw: bytes, match: str) -> None:
    with _client_for(lambda _: httpx.Response(200, content=raw)) as client:
        with pytest.raises(WeatherFetchError, match=match) as caught:
            client.fetch(AREA, date(2026, 1, 1), date(2026, 1, 1))
    _assert_private_error(caught.value, raw, "PRIVATE_JSON", "latitude=", "longitude=")


@pytest.mark.parametrize(
    "raw",
    [
        b'{"PRIVATE_DUPLICATE":1,"PRIVATE_DUPLICATE":2}',
        b'{"properties":{"parameter":{},"parameter":{}}}',
        b'{"properties":{"parameter":{"T2M":{},"T2M":{}}}}',
        b'{"properties":{"parameter":{"T2M":{"20260101":1,"20260101":2}}}}',
    ],
)
def test_duplicate_json_keys_at_any_depth_are_rejected_privately(raw: bytes) -> None:
    with _client_for(lambda _: httpx.Response(200, content=raw)) as client:
        with pytest.raises(WeatherFetchError, match="JSON") as caught:
            client.fetch(AREA, date(2026, 1, 1), date(2026, 1, 1))
    _assert_private_error(caught.value, raw, "PRIVATE_DUPLICATE", "latitude=", "longitude=")


@pytest.mark.parametrize("constant", [b"NaN", b"Infinity", b"-Infinity"])
def test_nonstandard_json_constants_are_rejected_privately(constant: bytes) -> None:
    raw = b'{"PRIVATE_CONSTANT":' + constant + b"}"
    with _client_for(lambda _: httpx.Response(200, content=raw)) as client:
        with pytest.raises(WeatherFetchError, match="JSON") as caught:
            client.fetch(AREA, date(2026, 1, 1), date(2026, 1, 1))
    _assert_private_error(caught.value, raw, "PRIVATE_CONSTANT", "latitude=", "longitude=")


def test_external_client_is_not_closed_by_context_manager() -> None:
    external = httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200, json={})))
    try:
        with NasaPowerClient(client=external, sleeper=lambda _: None, clock=lambda: NOW) as client:
            client.fetch(AREA, date(2026, 1, 1), date(2026, 1, 1))
        assert not external.is_closed
    finally:
        external.close()


def test_external_client_default_query_does_not_change_exact_power_parameters() -> None:
    seen = []
    external = httpx.Client(
        params={"private_default": "must-not-be-sent"},
        transport=httpx.MockTransport(
            lambda request: seen.append(request) or httpx.Response(200, json={})
        ),
    )
    try:
        with NasaPowerClient(client=external, sleeper=lambda _: None, clock=lambda: NOW) as client:
            client.fetch(AREA, date(2026, 1, 1), date(2026, 1, 1))
        assert "private_default" not in seen[0].url.params
        assert set(seen[0].url.params) == {
            "community",
            "format",
            "time-standard",
            "start",
            "end",
            "latitude",
            "longitude",
            "parameters",
        }
    finally:
        external.close()


def test_external_client_headers_cookies_and_auth_do_not_pollute_request() -> None:
    seen = []
    external = httpx.Client(
        auth=("PRIVATE_USER", "PRIVATE_PASSWORD"),
        cookies={"PRIVATE_COOKIE": "PRIVATE_COOKIE_VALUE"},
        headers={"X-Private-Default": "PRIVATE_HEADER_VALUE"},
        transport=httpx.MockTransport(
            lambda request: seen.append(request) or httpx.Response(200, json={})
        ),
    )
    try:
        with NasaPowerClient(client=external, sleeper=lambda _: None, clock=lambda: NOW) as client:
            client.fetch(AREA, date(2026, 1, 1), date(2026, 1, 1))
        request = seen[0]
        assert "authorization" not in request.headers
        assert "cookie" not in request.headers
        assert "x-private-default" not in request.headers
        assert set(request.headers) == {"host"}
    finally:
        external.close()


def test_owned_transport_is_closed() -> None:
    class TrackingTransport(httpx.BaseTransport):
        closed = False

        def handle_request(self, request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={})

        def close(self) -> None:
            self.closed = True

    transport = TrackingTransport()
    with NasaPowerClient(transport=transport, sleeper=lambda _: None, clock=lambda: NOW) as client:
        client.fetch(AREA, date(2026, 1, 1), date(2026, 1, 1))
    assert transport.closed

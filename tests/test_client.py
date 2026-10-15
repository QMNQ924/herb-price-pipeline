import json
import traceback
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from email.utils import format_datetime

import httpx
import pytest

import herb_price_pipeline.client as client_module
from herb_price_pipeline.client import AccessBlocked, FetchError, ZyctdClient
from herb_price_pipeline.models import RequestIds, SeriesConfig


SERIES = SeriesConfig(
    series_id="dangshen-hehuachi",
    herb="党参",
    market="荷花池药市",
    origin="甘肃",
    specification="小条",
    unit=None,
    request=RequestIds(tcm_id="132", product_id=7, area_id=510199, m_id=15101990001320200, mbs_id=13202),
)


_created_clients = []


@pytest.fixture(autouse=True)
def close_test_clients():
    yield
    while _created_clients:
        _created_clients.pop().close()


def client_for(handler, delays=None, clock=None):
    transport = httpx.MockTransport(handler)
    options = {"transport": transport, "sleeper": delays.append if delays is not None else lambda _: None}
    if clock is not None:
        options["clock"] = clock
    client = ZyctdClient(**options)
    _created_clients.append(client)
    return client


def assert_private_raw_evidence(error, raw):
    assert error.raw_bytes == raw
    for rendered in (str(error), repr(error), "".join(traceback.format_exception(error))):
        assert "PRIVATE_SENTINEL" not in rendered
        assert repr(raw) not in rendered


def test_request_body_headers_and_exact_raw_decimal_response():
    seen = []
    raw = b'{"code":1,"data":{"price":39.125}}'

    def handler(request):
        seen.append(request)
        return httpx.Response(200, content=raw)

    result = client_for(handler).fetch(SERIES, [2020, 2021])
    request = seen[0]
    assert str(request.url) == "https://www.zyctd.com/api/data-service/api/v1/product/getSpecPrice"
    assert request.method == "POST"
    assert json.loads(request.content) == {
        "init": 0, "tcmId": "132", "productId": 7, "areaId": 510199,
        "mId": 15101990001320200, "mbsId": 13202, "priceType": "day", "years": "2020,2021",
    }
    assert request.headers["Accept"] == "application/json"
    assert request.headers["Content-Type"] == "application/json"
    assert request.headers["plat_id"] == "1001"
    assert request.headers["X-Requested-With"] == "XMLHttpRequest"
    assert request.headers["Referer"] == "https://www.zyctd.com/data/price.html?id=132&type=1"
    assert set(request.headers) == {
        "host", "content-length", "accept", "content-type", "plat_id", "x-requested-with", "referer"
    }
    assert not any(key in request.headers for key in ("cookie", "authorization", "user-agent", "x-token"))
    assert result.raw_bytes == raw
    assert result.payload["code"] == 1  # business code validation belongs to the parser
    assert result.payload["data"]["price"] == Decimal("39.125")


def test_referer_uses_the_requested_herb_tcm_id():
    seen = []
    series = SeriesConfig(
        series_id="test-herb",
        herb="测试药材",
        market="测试市场",
        origin=None,
        specification="统货",
        unit=None,
        request=RequestIds(tcm_id="999", product_id=7, area_id=510199, m_id=1, mbs_id=2),
    )

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={})

    client_for(handler).fetch(series, [2026])

    assert seen[0].headers["Referer"] == "https://www.zyctd.com/data/price.html?id=999&type=1"


def test_external_client_and_hooks_cannot_be_injected():
    hooked = []
    injected = httpx.Client(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json={})),
        auth=("private-user", "private-password"),
        cookies={"session": "private-cookie"},
        headers={"X-Token": "private-token"},
        event_hooks={"request": [lambda request: hooked.append(request)]},
    )
    try:
        with pytest.raises(TypeError):
            ZyctdClient(injected)
        with pytest.raises(TypeError):
            ZyctdClient(client=injected)
        with pytest.raises(TypeError):
            ZyctdClient(event_hooks={"request": [lambda request: None]})
        assert hooked == []
    finally:
        injected.close()


def test_redirect_does_not_make_second_request():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(307, headers={"Location": "https://elsewhere.example/private"})

    with pytest.raises(FetchError, match="307"):
        client_for(handler).fetch(SERIES, [2020])

    assert len(seen) == 1
    assert "cookie" not in seen[0].headers


@pytest.mark.parametrize("years", [[], [True], ["2020"], [2020.0], [0], [-1], [99999]])
def test_invalid_years_are_rejected_before_network(years):
    seen = []
    with pytest.raises(ValueError, match="years"):
        client_for(lambda request: seen.append(request) or httpx.Response(200, json={})).fetch(SERIES, years)
    assert seen == []


def test_server_failures_retry_three_times_with_bounded_delays():
    delays = []
    attempts = []

    def handler(request):
        attempts.append(request)
        return httpx.Response(503, content=b"private response details")

    with pytest.raises(FetchError) as error:
        client_for(handler, delays).fetch(SERIES, [2020])
    assert len(attempts) == 4
    assert delays == [30, 120, 300]
    assert "private response details" not in str(error.value)


def test_network_errors_retry_three_times_without_leaking_exception_text():
    delays = []
    attempts = []

    def handler(request):
        attempts.append(request)
        raise httpx.ConnectError("secret cookie=value", request=request)

    with pytest.raises(FetchError) as error:
        client_for(handler, delays).fetch(SERIES, [2020])
    assert len(attempts) == 4
    assert delays == [30, 120, 300]
    assert "secret" not in str(error.value)
    assert error.value.raw_bytes is None


@pytest.mark.parametrize("status, expected_attempts", [(401, 1), (403, 1), (201, 1), (404, 1), (503, 4)])
def test_http_failure_preserves_exact_response_bytes_privately(status, expected_attempts):
    raw = b"PRIVATE_SENTINEL response bytes \x00\xff"
    attempts = []

    def handler(request):
        attempts.append(request)
        content = raw if len(attempts) == expected_attempts else b"earlier response"
        return httpx.Response(status, content=content)

    expected = AccessBlocked if status in (401, 403) else FetchError
    with pytest.raises(expected) as error:
        client_for(handler).fetch(SERIES, [2020])

    assert len(attempts) == expected_attempts
    assert_private_raw_evidence(error.value, raw)


@pytest.mark.parametrize("retry_after, expected_attempts", [(None, 1), ("invalid", 1), ("301", 1), ("0", 4)])
def test_rate_limit_abort_is_dedicated_and_preserves_exact_response_bytes(retry_after, expected_attempts):
    raw = b"PRIVATE_SENTINEL rate limit bytes \x00\xff"
    attempts = []

    def handler(request):
        attempts.append(request)
        headers = {} if retry_after is None else {"Retry-After": retry_after}
        content = raw if len(attempts) == expected_attempts else b"earlier rate limit response"
        return httpx.Response(429, headers=headers, content=content)

    with pytest.raises(FetchError) as error:
        client_for(handler).fetch(SERIES, [2020])

    assert len(attempts) == expected_attempts
    assert type(error.value) is getattr(client_module, "RateLimitExceeded", None)
    assert_private_raw_evidence(error.value, raw)


def test_network_failure_traceback_does_not_include_transport_secret():
    secret = "SENTINEL_PRIVATE_CREDENTIAL"

    def handler(request):
        raise httpx.ConnectError(secret, request=request)

    with pytest.raises(FetchError) as error:
        client_for(handler).fetch(SERIES, [2020])

    assert secret not in "".join(traceback.format_exception(error.value))


@pytest.mark.parametrize("status, expected", [(401, AccessBlocked), (403, AccessBlocked), (404, FetchError)])
def test_non_retryable_http_statuses_stop_immediately(status, expected):
    delays = []
    attempts = []

    def handler(request):
        attempts.append(request)
        return httpx.Response(status, content=b"secret")

    with pytest.raises(expected) as error:
        client_for(handler, delays).fetch(SERIES, [2020])
    assert len(attempts) == 1
    assert delays == []
    assert "secret" not in str(error.value)


def test_rate_limit_uses_delta_seconds_within_four_attempt_cap():
    delays = []
    attempts = []

    def handler(request):
        attempts.append(request)
        return httpx.Response(429, headers={"Retry-After": "12"})

    with pytest.raises(FetchError):
        client_for(handler, delays).fetch(SERIES, [2020])
    assert len(attempts) == 4
    assert delays == [12, 12, 12]


def test_rate_limit_accepts_whitespace_around_delta_seconds():
    attempts = []
    delays = []

    def handler(request):
        attempts.append(request)
        if len(attempts) == 1:
            return httpx.Response(429, headers={"Retry-After": " 12 "})
        return httpx.Response(200, json={})

    client_for(handler, delays).fetch(SERIES, [2020])
    assert len(attempts) == 2
    assert delays == [12]


def test_very_long_retry_after_digits_raise_sanitized_fetch_error():
    attempts = []

    def handler(request):
        attempts.append(request)
        return httpx.Response(429, headers={"Retry-After": "9" * 5000})

    with pytest.raises(FetchError, match="Retry-After"):
        client_for(handler).fetch(SERIES, [2020])
    assert len(attempts) == 1


def test_rate_limit_accepts_http_date_against_injected_utc_clock():
    now = datetime(2026, 10, 14, 12, 0, tzinfo=timezone.utc)
    delays = []
    attempts = []
    retry_after = format_datetime(now + timedelta(seconds=40), usegmt=True)

    def handler(request):
        attempts.append(request)
        if len(attempts) == 1:
            return httpx.Response(429, headers={"Retry-After": retry_after})
        return httpx.Response(200, json={})

    client_for(handler, delays, clock=lambda: now).fetch(SERIES, [2020])
    assert len(attempts) == 2
    assert delays == [40]


def test_past_retry_after_http_date_retries_immediately():
    now = datetime(2026, 10, 14, 12, 0, tzinfo=timezone.utc)
    attempts = []
    delays = []
    retry_after = format_datetime(now - timedelta(days=1), usegmt=True)

    def handler(request):
        attempts.append(request)
        if len(attempts) == 1:
            return httpx.Response(429, headers={"Retry-After": retry_after})
        return httpx.Response(200, json={})

    client_for(handler, delays, clock=lambda: now).fetch(SERIES, [2020])
    assert len(attempts) == 2
    assert delays == [0]


@pytest.mark.parametrize("header", [None, "tomorrow", "-1", "NaN", "Infinity", "1e2", "1.5", "301", "999999"])
def test_rate_limit_without_valid_retry_after_fails_immediately(header):
    delays = []
    attempts = []

    def handler(request):
        attempts.append(request)
        headers = {} if header is None else {"Retry-After": header}
        return httpx.Response(429, headers=headers)

    with pytest.raises(FetchError, match="Retry-After"):
        client_for(handler, delays).fetch(SERIES, [2020])
    assert len(attempts) == 1
    assert delays == []


@pytest.mark.parametrize("raw, expected", [
    (b"", FetchError),
    (b"<html>error</html>", FetchError),
    ("请登录后查看".encode(), AccessBlocked),
    ("请输入验证码".encode(), AccessBlocked),
])
def test_invalid_json_and_access_challenges(raw, expected):
    with pytest.raises(expected):
        client_for(lambda _: httpx.Response(200, content=raw)).fetch(SERIES, [2020])


def test_non_object_json_root_is_rejected():
    with pytest.raises(FetchError, match="root"):
        client_for(lambda _: httpx.Response(200, content=b"[]")).fetch(SERIES, [2020])


@pytest.mark.parametrize("raw", [b"broken JSON PRIVATE_SENTINEL", b"[]"])
def test_http_200_decode_error_carries_raw_bytes_without_exposing_them(raw):
    with pytest.raises(FetchError) as error:
        client_for(lambda _: httpx.Response(200, content=raw)).fetch(SERIES, [2020])

    assert error.value.raw_bytes == raw
    for rendered in (str(error.value), repr(error.value), "".join(traceback.format_exception(error.value))):
        assert "PRIVATE_SENTINEL" not in rendered
        assert repr(raw) not in rendered


@pytest.mark.parametrize("raw", ["请登录 SESSION_SENTINEL".encode(), "请输入验证码 SESSION_SENTINEL".encode()])
def test_challenge_error_carries_raw_bytes_without_exposing_them(raw):
    with pytest.raises(AccessBlocked) as error:
        client_for(lambda _: httpx.Response(200, content=raw)).fetch(SERIES, [2020])

    assert error.value.raw_bytes == raw
    for rendered in (str(error.value), repr(error.value), "".join(traceback.format_exception(error.value))):
        assert "SESSION_SENTINEL" not in rendered
        assert repr(raw) not in rendered


@pytest.mark.parametrize("status", [201, 202, 299, 301, 302, 307])
def test_only_http_200_can_be_parsed(status):
    attempts = []

    def handler(request):
        attempts.append(request)
        return httpx.Response(status, json={})

    with pytest.raises(FetchError, match=str(status)):
        client_for(handler).fetch(SERIES, [2020])
    assert len(attempts) == 1


def test_context_manager_closes_owned_transport():
    class TrackingTransport(httpx.BaseTransport):
        closed = False

        def handle_request(self, request):
            return httpx.Response(200, json={})

        def close(self):
            self.closed = True

    transport = TrackingTransport()
    with ZyctdClient(transport=transport, sleeper=lambda _: None) as client:
        client.fetch(SERIES, [2020])
    assert transport.closed


def test_close_closes_owned_transport():
    class TrackingTransport(httpx.BaseTransport):
        closed = False

        def handle_request(self, request):
            return httpx.Response(200, json={})

        def close(self):
            self.closed = True

    transport = TrackingTransport()
    client = ZyctdClient(transport=transport)
    client.close()
    assert transport.closed

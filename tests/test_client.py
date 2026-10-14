import json
import traceback
from decimal import Decimal

import httpx
import pytest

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


def client_for(handler, delays=None):
    transport = httpx.MockTransport(handler)
    return ZyctdClient(httpx.Client(transport=transport), sleeper=(delays.append if delays is not None else lambda _: None))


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
    assert not any(key in request.headers for key in ("cookie", "authorization", "user-agent", "x-token"))
    assert result.raw_bytes == raw
    assert result.payload["code"] == 1  # business code validation belongs to the parser
    assert result.payload["data"]["price"] == Decimal("39.125")


def test_injected_client_credentials_are_not_sent():
    seen = []
    transport = httpx.MockTransport(lambda request: seen.append(request) or httpx.Response(200, json={}))
    injected = httpx.Client(
        transport=transport,
        auth=("private-user", "private-password"),
        cookies={"session": "private-cookie"},
        headers={"X-Token": "private-token"},
    )

    ZyctdClient(injected, sleeper=lambda _: None).fetch(SERIES, [2020])

    assert "authorization" not in seen[0].headers
    assert "cookie" not in seen[0].headers
    assert "x-token" not in seen[0].headers


def test_redirect_does_not_forward_client_cookies_or_make_second_request():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(307, headers={"Location": "https://elsewhere.example/private"})

    injected = httpx.Client(
        transport=httpx.MockTransport(handler),
        follow_redirects=True,
        cookies={"session": "private-cookie"},
    )
    with pytest.raises(FetchError, match="307"):
        ZyctdClient(injected, sleeper=lambda _: None).fetch(SERIES, [2020])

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


def test_rate_limit_uses_retry_after_within_four_attempt_cap():
    delays = []
    attempts = []

    def handler(request):
        attempts.append(request)
        return httpx.Response(429, headers={"Retry-After": "1.5"})

    with pytest.raises(FetchError):
        client_for(handler, delays).fetch(SERIES, [2020])
    assert len(attempts) == 4
    assert delays == [1.5, 1.5, 1.5]


@pytest.mark.parametrize("header", [None, "tomorrow", "-1", "NaN", "Infinity"])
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

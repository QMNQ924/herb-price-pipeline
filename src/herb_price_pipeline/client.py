"""Public, credential-free HTTP access to the zyctd price endpoint."""

import json
import time
from collections.abc import Callable
from datetime import datetime, timezone
from decimal import Decimal
from email.utils import parsedate_to_datetime

import httpx

from .models import FetchResult, SeriesConfig


ENDPOINT = "https://www.zyctd.com/api/data-service/api/v1/product/getSpecPrice"
HEADERS = {
    "Accept": "application/json",
    "Content-Type": "application/json",
    "plat_id": "1001",
    "X-Requested-With": "XMLHttpRequest",
}
_RETRY_DELAYS = (30, 120, 300)
MAX_RETRY_AFTER_SECONDS = 300


class FetchError(RuntimeError):
    """The endpoint could not provide a usable JSON response."""

    def __init__(self, message: str, raw_bytes: bytes | None = None) -> None:
        super().__init__(message)
        self.raw_bytes = raw_bytes


class AccessBlocked(FetchError):
    """The endpoint requested authentication or a human challenge."""


class RateLimitExceeded(FetchError):
    """A rate limit requires stopping the current collection batch."""


class ZyctdClient:
    def __init__(
        self,
        transport: httpx.BaseTransport | None = None,
        sleeper: Callable[[float], None] = time.sleep,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        if transport is not None and not isinstance(transport, httpx.BaseTransport):
            raise TypeError("transport must be an httpx.BaseTransport")
        self._client = httpx.Client(
            timeout=httpx.Timeout(30.0, read=60.0),
            transport=transport,
            trust_env=False,
        )
        self._sleeper = sleeper
        self._clock = clock

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "ZyctdClient":
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        self.close()

    def _retry_after_seconds(self, value: str | None, raw_bytes: bytes) -> float:
        if value is None:
            raise RateLimitExceeded("HTTP 429 requires a valid Retry-After value", raw_bytes)
        value = value.strip()
        if value.isascii() and value.isdecimal():
            try:
                delay = int(value)
            except ValueError:
                raise RateLimitExceeded("HTTP 429 requires a valid Retry-After value", raw_bytes) from None
        else:
            try:
                date = parsedate_to_datetime(value)
                if date.tzinfo is None:
                    raise ValueError("Retry-After date needs a timezone")
                delay = max(0.0, (date.astimezone(timezone.utc) - self._clock()).total_seconds())
            except (ValueError, TypeError, OverflowError, IndexError):
                raise RateLimitExceeded("HTTP 429 requires a valid Retry-After value", raw_bytes) from None
        if delay > MAX_RETRY_AFTER_SECONDS:
            raise RateLimitExceeded("HTTP 429 Retry-After exceeds the wait limit", raw_bytes)
        return delay

    def fetch(self, series: SeriesConfig, years: list[int]) -> FetchResult:
        if not years or any(type(year) is not int or not 1900 <= year <= 2100 for year in years):
            raise ValueError("years must be nonempty integers between 1900 and 2100")

        ids = series.request
        request_headers = {
            **HEADERS,
            "Referer": str(
                httpx.URL("https://www.zyctd.com/data/price.html").copy_with(
                    params={"id": ids.tcm_id, "type": "1"}
                )
            ),
        }
        body = {
            "init": 0,
            "tcmId": ids.tcm_id,
            "productId": ids.product_id,
            "areaId": ids.area_id,
            "mId": ids.m_id,
            "mbsId": ids.mbs_id,
            "priceType": "day",
            "years": ",".join(str(year) for year in years),
        }

        for attempt in range(4):
            # A standalone Request avoids client-wide default headers.
            request = httpx.Request("POST", ENDPOINT, headers=request_headers, json=body)
            try:
                response = self._client.send(request, auth=None, follow_redirects=False)
            except httpx.TransportError:
                if attempt == 3:
                    raise FetchError("network request failed after four attempts") from None
                self._sleeper(_RETRY_DELAYS[attempt])
                continue

            status = response.status_code
            if status in (401, 403):
                raise AccessBlocked(f"access blocked (HTTP {status})", response.content)
            if status == 429:
                delay = self._retry_after_seconds(response.headers.get("Retry-After"), response.content)
                if attempt == 3:
                    raise RateLimitExceeded("HTTP 429 after four attempts", response.content)
                self._sleeper(delay)
                continue
            if 500 <= status <= 599:
                if attempt == 3:
                    raise FetchError(f"HTTP {status} after four attempts", response.content)
                self._sleeper(_RETRY_DELAYS[attempt])
                continue
            if status != 200:
                raise FetchError(f"unexpected HTTP {status}", response.content)

            raw = response.content
            try:
                payload = json.loads(raw, parse_float=Decimal)
            except (ValueError, UnicodeError):
                preview = raw.decode("utf-8", errors="replace")[:1000]
                if "登录" in preview or "验证码" in preview:
                    raise AccessBlocked("access challenge in response", raw_bytes=raw) from None
                raise FetchError("invalid JSON response", raw_bytes=raw) from None
            if not isinstance(payload, dict):
                raise FetchError("JSON root must be an object", raw_bytes=raw)
            return FetchResult(raw_bytes=raw, payload=payload)

        raise AssertionError("retry loop exhausted unexpectedly")

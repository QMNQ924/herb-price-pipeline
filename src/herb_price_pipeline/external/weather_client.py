"""Strict, auditable access to NASA POWER daily weather data."""

import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

from .models import ProductionArea


ENDPOINT = "https://power.larc.nasa.gov/api/temporal/daily/point"
POWER_PARAMETERS = (
    "T2M",
    "T2M_MAX",
    "T2M_MIN",
    "PRECTOTCORR",
    "RH2M",
    "WS2M",
    "ALLSKY_SFC_SW_DWN",
)
_RETRY_DELAYS = (2, 5, 10)
MAX_RETRY_AFTER_SECONDS = 60


@dataclass(frozen=True)
class WeatherFetchResult:
    raw_bytes: bytes
    payload: dict[str, Any]
    fetched_at: datetime
    request_url: str


class WeatherFetchError(RuntimeError):
    """NASA POWER did not return a usable response."""

    def __init__(self, message: str, raw_bytes: bytes | None = None) -> None:
        super().__init__(message)
        self.raw_bytes = raw_bytes


class WeatherRateLimitExceeded(WeatherFetchError):
    """NASA POWER rate limiting exhausted the bounded retry budget."""


def _reject_duplicate_json_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _reject_nonstandard_json_constant(value: str) -> None:
    raise ValueError("nonstandard JSON constant")


class NasaPowerClient:
    def __init__(
        self,
        client: httpx.Client | None = None,
        transport: httpx.BaseTransport | None = None,
        sleeper: Callable[[float], None] = time.sleep,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        if client is not None and transport is not None:
            raise TypeError("client and transport cannot both be provided")
        if client is not None and not isinstance(client, httpx.Client):
            raise TypeError("client must be an httpx.Client")
        if transport is not None and not isinstance(transport, httpx.BaseTransport):
            raise TypeError("transport must be an httpx.BaseTransport")

        self._owns_client = client is None
        self._client = client or httpx.Client(
            timeout=httpx.Timeout(30.0, read=60.0),
            transport=transport,
            trust_env=False,
        )
        self._sleeper = sleeper
        self._clock = clock

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> "NasaPowerClient":
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        self.close()

    @staticmethod
    def _validate_dates(start_date: date, end_date: date) -> None:
        if type(start_date) is not date or type(end_date) is not date:
            raise TypeError("start_date and end_date must be dates")
        if start_date > end_date:
            raise ValueError("start_date must not be after end_date")

    def _rate_limit_delay(self, value: str | None, fallback: float) -> float:
        if value is None:
            return fallback
        value = value.strip()
        if value.isascii() and value.isdecimal():
            try:
                return min(float(int(value)), MAX_RETRY_AFTER_SECONDS)
            except (ValueError, OverflowError):
                return fallback
        try:
            retry_at = parsedate_to_datetime(value)
            if retry_at.tzinfo is None or retry_at.utcoffset() != timedelta(0):
                return fallback
            delay = max(
                0.0,
                (retry_at.astimezone(timezone.utc) - self._utc_now()).total_seconds(),
            )
        except (ValueError, TypeError, OverflowError, IndexError):
            return fallback
        return min(delay, MAX_RETRY_AFTER_SECONDS)

    def _utc_now(self) -> datetime:
        value = self._clock()
        if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
            raise WeatherFetchError("clock must return a timezone-aware datetime")
        return value.astimezone(timezone.utc)

    def fetch(
        self,
        area: ProductionArea,
        start_date: date,
        end_date: date,
    ) -> WeatherFetchResult:
        self._validate_dates(start_date, end_date)
        params = {
            "community": "AG",
            "format": "JSON",
            "time-standard": "LST",
            "start": start_date.strftime("%Y%m%d"),
            "end": end_date.strftime("%Y%m%d"),
            "latitude": f"{area.latitude:.5f}",
            "longitude": f"{area.longitude:.5f}",
            "parameters": ",".join(POWER_PARAMETERS),
        }

        for attempt in range(4):
            request = httpx.Request("GET", ENDPOINT, params=params)
            request_url = str(request.url)
            try:
                response = self._client.send(request, auth=None, follow_redirects=False)
            except httpx.DecodingError:
                if attempt == 3:
                    raise WeatherFetchError("response decoding failed after four attempts") from None
                self._sleeper(_RETRY_DELAYS[attempt])
                continue
            except httpx.TransportError:
                if attempt == 3:
                    raise WeatherFetchError("network request failed after four attempts") from None
                self._sleeper(_RETRY_DELAYS[attempt])
                continue

            try:
                raw = response.content
            except httpx.DecodingError:
                if attempt == 3:
                    raise WeatherFetchError("response decoding failed after four attempts") from None
                self._sleeper(_RETRY_DELAYS[attempt])
                continue
            status = response.status_code
            if status == 429:
                if attempt == 3:
                    raise WeatherRateLimitExceeded("HTTP 429 after four attempts", raw)
                delay = self._rate_limit_delay(
                    response.headers.get("Retry-After"),
                    _RETRY_DELAYS[attempt],
                )
                self._sleeper(delay)
                continue
            if 500 <= status <= 599:
                if attempt == 3:
                    raise WeatherFetchError(f"HTTP {status} after four attempts", raw)
                self._sleeper(_RETRY_DELAYS[attempt])
                continue
            if status != 200:
                raise WeatherFetchError(f"unexpected HTTP {status}", raw)

            try:
                payload = json.loads(
                    raw,
                    object_pairs_hook=_reject_duplicate_json_keys,
                    parse_constant=_reject_nonstandard_json_constant,
                )
            except (ValueError, UnicodeError):
                raise WeatherFetchError("invalid JSON response", raw) from None
            if not isinstance(payload, dict):
                raise WeatherFetchError("JSON root must be an object", raw)
            return WeatherFetchResult(
                raw_bytes=raw,
                payload=payload,
                fetched_at=self._utc_now(),
                request_url=request_url,
            )

        raise AssertionError("retry loop exhausted unexpectedly")

import json
import re
from pathlib import Path
from typing import Any

from .models import RequestIds, SeriesConfig


class ConfigError(ValueError):
    """Raised when a series configuration is missing or invalid."""


_SERIES_ID_PATTERN = re.compile(r"[a-z0-9]+(?:[._-][a-z0-9]+)*\Z")
_WINDOWS_RESERVED_NAMES = {"con", "prn", "aux", "nul"} | {
    f"{prefix}{number}" for prefix in ("com", "lpt") for number in range(1, 10)
}


def _validate_series_id(value: str, context: str) -> str:
    if not _SERIES_ID_PATTERN.fullmatch(value):
        raise ConfigError(f"{context}.series_id must be a safe lowercase filesystem component")
    basename = value.split(".", 1)[0]
    if basename in _WINDOWS_RESERVED_NAMES:
        raise ConfigError(f"{context}.series_id must not be a Windows reserved name")
    return value


def _required_text(item: dict[str, Any], key: str, context: str) -> str:
    value = item.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{context}.{key} must be a non-empty string")
    return value.strip()


def load_series(path: Path) -> list[SeriesConfig]:
    try:
        with path.open(encoding="utf-8") as config_file:
            document = json.load(config_file)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ConfigError(f"could not load series configuration: {exc}") from exc

    if not isinstance(document, dict):
        raise ConfigError("configuration must be a JSON object")
    entries = document.get("series")
    if not isinstance(entries, list) or not entries:
        raise ConfigError("series must be a non-empty list")

    result: list[SeriesConfig] = []
    seen_ids: set[str] = set()
    for index, item in enumerate(entries):
        context = f"series[{index}]"
        if not isinstance(item, dict):
            raise ConfigError(f"{context} must be an object")

        raw_series_id = item.get("series_id")
        series_id = _required_text(item, "series_id", context)
        if raw_series_id != series_id:
            raise ConfigError(f"{context}.series_id must not have surrounding whitespace")
        _validate_series_id(series_id, context)
        if series_id in seen_ids:
            raise ConfigError(f"duplicate series_id: {series_id}")
        seen_ids.add(series_id)

        herb = _required_text(item, "herb", context)
        market = _required_text(item, "market", context)
        origin = _required_text(item, "origin", context)
        specification = _required_text(item, "specification", context)
        unit = item.get("unit")
        if unit is not None and (not isinstance(unit, str) or not unit.strip()):
            raise ConfigError(f"{context}.unit must be a non-empty string or null")

        request_data = item.get("request")
        if not isinstance(request_data, dict):
            raise ConfigError(f"{context}.request must be an object")
        tcm_id = request_data.get("tcmId")
        if not isinstance(tcm_id, str) or not tcm_id.strip():
            raise ConfigError(f"{context}.request.tcmId must be a non-empty string")

        numeric_ids: dict[str, int] = {}
        for key in ("productId", "areaId", "mId", "mbsId"):
            value = request_data.get(key)
            if type(value) is not int:
                raise ConfigError(f"{context}.request.{key} must be an integer")
            numeric_ids[key] = value

        result.append(
            SeriesConfig(
                series_id=series_id,
                herb=herb,
                market=market,
                origin=origin,
                specification=specification,
                unit=unit,
                request=RequestIds(
                    tcm_id=tcm_id,
                    product_id=numeric_ids["productId"],
                    area_id=numeric_ids["areaId"],
                    m_id=numeric_ids["mId"],
                    mbs_id=numeric_ids["mbsId"],
                ),
            )
        )
    return result

import json
from pathlib import Path

import pytest

from herb_price_pipeline.config import ConfigError, load_series


def _write_config(tmp_path: Path, series: list[dict]) -> Path:
    path = tmp_path / "series.json"
    path.write_text(json.dumps({"series": series}), encoding="utf-8")
    return path


def _valid_series(series_id: str = "zyctd-dangshen-bozhou-gansu-zhongtiao") -> dict:
    return {
        "series_id": series_id,
        "herb": "党参",
        "market": "亳州药市",
        "origin": "甘肃",
        "specification": "中条",
        "unit": None,
        "request": {
            "tcmId": "132",
            "productId": 7,
            "areaId": 341699,
            "mId": 13416990001320100,
            "mbsId": 13201,
        },
    }


def test_load_series_maps_request_keys_to_request_ids(tmp_path: Path) -> None:
    series = load_series(_write_config(tmp_path, [_valid_series()]))

    assert len(series) == 1
    assert series[0].series_id == "zyctd-dangshen-bozhou-gansu-zhongtiao"
    assert series[0].request.tcm_id == "132"
    assert series[0].request.product_id == 7
    assert series[0].request.area_id == 341699
    assert series[0].request.m_id == 13416990001320100
    assert series[0].request.mbs_id == 13201


def test_load_series_rejects_duplicate_series_id(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="duplicate.*series_id"):
        load_series(_write_config(tmp_path, [_valid_series(), _valid_series()]))


@pytest.mark.parametrize("series_id", ["../escaped", "/absolute", "C:\\escape", "SeriesA", "con", "con.data", "s1.", "s1 "])
def test_load_series_rejects_unsafe_series_id(tmp_path: Path, series_id: str) -> None:
    with pytest.raises(ConfigError, match="series_id"):
        load_series(_write_config(tmp_path, [_valid_series(series_id)]))


def test_load_series_rejects_missing_m_id(tmp_path: Path) -> None:
    series = _valid_series()
    del series["request"]["mId"]

    with pytest.raises(ConfigError, match="mId"):
        load_series(_write_config(tmp_path, [series]))


def test_load_series_normalizes_names_before_duplicate_check(tmp_path: Path) -> None:
    padded = _valid_series("s1")
    padded.update(herb=" 党参 ", market=" 亳州药市 ", origin=" 甘肃 ", specification=" 中条 ")
    loaded = load_series(_write_config(tmp_path, [padded]))

    assert loaded[0].series_id == "s1"
    assert loaded[0].herb == "党参"
    assert loaded[0].market == "亳州药市"
    assert loaded[0].origin == "甘肃"
    assert loaded[0].specification == "中条"

    with pytest.raises(ConfigError, match="duplicate.*series_id"):
        load_series(_write_config(tmp_path, [padded, _valid_series("s1")]))


def test_load_series_wraps_invalid_utf8_in_config_error(tmp_path: Path) -> None:
    path = tmp_path / "series.json"
    path.write_bytes(b"\xff")

    with pytest.raises(ConfigError, match="could not load series configuration"):
        load_series(path)


def test_production_config_contains_all_verified_dangshen_market_series() -> None:
    config_path = Path(__file__).parents[1] / "config" / "series.json"
    loaded = load_series(config_path)
    identities = {
        (
            item.series_id,
            item.market,
            item.origin,
            item.specification,
            item.request.area_id,
            item.request.m_id,
            item.request.mbs_id,
        )
        for item in loaded
    }

    assert identities == {
        ("zyctd-dangshen-anguo-gansu-zhongtiao", "安国药市", "甘肃", "中条", 130699, 11306990001320100, 13201),
        ("zyctd-dangshen-anguo-gansu-xiaotiao", "安国药市", "甘肃", "小条", 130699, 11306990001320200, 13202),
        ("zyctd-dangshen-bozhou-gansu-zhongtiao", "亳州药市", "甘肃", "中条", 341699, 13416990001320100, 13201),
        ("zyctd-dangshen-bozhou-gansu-xiaotiao", "亳州药市", "甘肃", "小条", 341699, 13416990001320200, 13202),
        ("zyctd-dangshen-hehuachi-gansu-zhongtiao", "荷花池药市", "甘肃", "中条", 510199, 15101990001320100, 13201),
        ("zyctd-dangshen-hehuachi-gansu-xiaotiao", "荷花池药市", "甘肃", "小条", 510199, 15101990001320200, 13202),
        ("zyctd-dangshen-yulin-gansu-zhongtiao", "玉林药市", "甘肃", "中条", 450999, 14509990001320100, 13201),
        ("zyctd-dangshen-yulin-gansu-xiaotiao", "玉林药市", "甘肃", "小条", 450999, 14509990001320200, 13202),
    }
    assert all(item.herb == "党参" for item in loaded)
    assert all(item.unit is None for item in loaded)
    assert all(item.request.tcm_id == "132" for item in loaded)
    assert all(item.request.product_id == 7 for item in loaded)

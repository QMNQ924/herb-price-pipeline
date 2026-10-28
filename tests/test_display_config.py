from dataclasses import FrozenInstanceError
import hashlib
import json
from pathlib import Path

import pytest
from sqlalchemy import create_engine, func, select

from herb_price_pipeline.config import load_series
from herb_price_pipeline.database.display_config import (
    DisplayEntry,
    apply_display_config,
)
from herb_price_pipeline.database.models import (
    Base,
    DataSource,
    Herb,
    HerbDisplayConfig,
    HerbSpecification,
    Market,
    PriceSeries,
    Region,
)
from herb_price_pipeline.database.session import create_session_factory


EXPECTED_DISPLAY_CONFIG = [
    {
        "herb_code": "dangshen",
        "primary_series_code": "zyctd-dangshen-anguo-gansu-zhongtiao",
        "display_order": 1,
    },
    {
        "herb_code": "huangqi",
        "primary_series_code": "zyctd-huangqi-anguo-gansu-jiazhongtongge",
        "display_order": 2,
    },
    {
        "herb_code": "danggui",
        "primary_series_code": "zyctd-danggui-bozhou-gansu-xiangzhuang",
        "display_order": 3,
    },
    {
        "herb_code": "gancao",
        "primary_series_code": "zyctd-gancao-bozhou-jiaoguang-58ding",
        "display_order": 4,
    },
    {
        "herb_code": "baizhu",
        "primary_series_code": "zyctd-baizhu-anguo-anhui-tongge",
        "display_order": 5,
    },
    {
        "herb_code": "fuling",
        "primary_series_code": "zyctd-fuling-anguo-anhui-zhongxinding",
        "display_order": 6,
    },
    {
        "herb_code": "danshen",
        "primary_series_code": "zyctd-danshen-anguo-shandong-tongge",
        "display_order": 7,
    },
    {
        "herb_code": "maidong",
        "primary_series_code": "zyctd-maidong-anguo-sichuan-tong",
        "display_order": 8,
    },
    {
        "herb_code": "chuanxiong",
        "primary_series_code": "zyctd-chuanxiong-anguo-sichuan-kangtongge",
        "display_order": 9,
    },
]


@pytest.fixture
def seeded_display_database():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    session_factory = create_session_factory(engine)
    with session_factory.begin() as session:
        source = DataSource(code="zyctd", name="中药材天地网")
        dangshen = Herb(code="dangshen", name="党参")
        huangqi = Herb(code="huangqi", name="黄芪")
        anguo = Market(code="anguo", name="安国药市")
        bozhou = Market(code="bozhou", name="亳州药市")
        region = Region(code="gansu", name="甘肃", level="province")
        dangshen_spec = HerbSpecification(herb=dangshen, name="中条")
        huangqi_spec = HerbSpecification(herb=huangqi, name="甲中统个")
        primary = PriceSeries(
            series_code="zyctd-dangshen-anguo-gansu-zhongtiao",
            source=source,
            herb=dangshen,
            market=anguo,
            origin_region=region,
            specification=dangshen_spec,
            source_params={},
            unit_status="unknown",
        )
        alternative = PriceSeries(
            series_code="zyctd-dangshen-bozhou-gansu-zhongtiao",
            source=source,
            herb=dangshen,
            market=bozhou,
            origin_region=region,
            specification=dangshen_spec,
            source_params={},
            unit_status="unknown",
        )
        huangqi_series = PriceSeries(
            series_code="zyctd-huangqi-anguo-gansu-jiazhongtongge",
            source=source,
            herb=huangqi,
            market=anguo,
            origin_region=region,
            specification=huangqi_spec,
            source_params={},
            unit_status="unknown",
        )
        session.add_all([primary, alternative, huangqi_series])

    return session_factory


def test_display_entry_is_frozen() -> None:
    entry = DisplayEntry("dangshen", "series", 1)

    with pytest.raises(FrozenInstanceError):
        entry.display_order = 2


def test_apply_display_config_is_idempotent(seeded_display_database) -> None:
    entries = [
        DisplayEntry(
            herb_code="dangshen",
            primary_series_code="zyctd-dangshen-anguo-gansu-zhongtiao",
            display_order=1,
        )
    ]

    first = apply_display_config(seeded_display_database, entries)
    second = apply_display_config(seeded_display_database, entries)

    assert first == {"configured": 1}
    assert second == {"configured": 1}
    with seeded_display_database() as session:
        assert session.scalar(select(func.count()).select_from(HerbDisplayConfig)) == 1


def test_apply_display_config_adopts_public_code_for_imported_hashed_herb(
    seeded_display_database,
) -> None:
    generated_code = "herb_" + hashlib.sha256("党参".encode("utf-8")).hexdigest()[:16]
    with seeded_display_database.begin() as session:
        herb = session.scalar(select(Herb).where(Herb.code == "dangshen"))
        assert herb is not None
        herb.code = generated_code

    result = apply_display_config(
        seeded_display_database,
        [
            DisplayEntry(
                herb_code="dangshen",
                primary_series_code="zyctd-dangshen-anguo-gansu-zhongtiao",
                display_order=1,
            )
        ],
    )

    assert result == {"configured": 1}
    with seeded_display_database() as session:
        herb = session.scalar(select(Herb).where(Herb.code == "dangshen"))
        assert herb is not None
        config = session.get(HerbDisplayConfig, herb.id)
        assert config is not None
        assert config.primary_series_id == session.scalar(
            select(PriceSeries.id).where(
                PriceSeries.series_code
                == "zyctd-dangshen-anguo-gansu-zhongtiao"
            )
        )


def test_apply_display_config_rejects_swapped_public_codes_for_hashed_herbs(
    seeded_display_database,
) -> None:
    with seeded_display_database.begin() as session:
        for herb in session.scalars(select(Herb)).all():
            herb.code = (
                "herb_" + hashlib.sha256(herb.name.encode("utf-8")).hexdigest()[:16]
            )

    with pytest.raises(ValueError, match="public herb code.*does not match"):
        apply_display_config(
            seeded_display_database,
            [
                DisplayEntry(
                    "dangshen",
                    "zyctd-huangqi-anguo-gansu-jiazhongtongge",
                    1,
                ),
                DisplayEntry(
                    "huangqi",
                    "zyctd-dangshen-anguo-gansu-zhongtiao",
                    2,
                ),
            ],
        )

    with seeded_display_database() as session:
        assert session.scalar(select(func.count()).select_from(HerbDisplayConfig)) == 0
        assert sorted(session.scalars(select(Herb.code)).all()) == sorted(
            [
                "herb_" + hashlib.sha256("党参".encode("utf-8")).hexdigest()[:16],
                "herb_" + hashlib.sha256("黄芪".encode("utf-8")).hexdigest()[:16],
            ]
        )


def test_apply_display_config_rejects_missing_herb(
    seeded_display_database,
) -> None:
    entry = DisplayEntry(
        "missing",
        "zyctd-dangshen-anguo-gansu-zhongtiao",
        1,
    )

    with pytest.raises(ValueError, match="herb.*missing"):
        apply_display_config(seeded_display_database, [entry])


def test_apply_display_config_rejects_missing_series(
    seeded_display_database,
) -> None:
    entry = DisplayEntry("dangshen", "missing-series", 1)

    with pytest.raises(ValueError, match="series.*missing-series"):
        apply_display_config(seeded_display_database, [entry])


def test_apply_display_config_rejects_series_from_another_herb(
    seeded_display_database,
) -> None:
    entry = DisplayEntry(
        "huangqi",
        "zyctd-dangshen-anguo-gansu-zhongtiao",
        1,
    )

    with pytest.raises(ValueError, match="does not belong.*huangqi"):
        apply_display_config(seeded_display_database, [entry])


def test_apply_display_config_updates_existing_row_and_restores_visibility(
    seeded_display_database,
) -> None:
    apply_display_config(
        seeded_display_database,
        [
            DisplayEntry(
                "dangshen",
                "zyctd-dangshen-anguo-gansu-zhongtiao",
                1,
            )
        ],
    )
    with seeded_display_database.begin() as session:
        config = session.scalar(select(HerbDisplayConfig))
        config.public_visible = False

    result = apply_display_config(
        seeded_display_database,
        [
            DisplayEntry(
                "dangshen",
                "zyctd-dangshen-bozhou-gansu-zhongtiao",
                9,
            )
        ],
    )

    assert result == {"configured": 1}
    with seeded_display_database() as session:
        config = session.scalar(select(HerbDisplayConfig))
        alternative = session.scalar(
            select(PriceSeries).where(
                PriceSeries.series_code
                == "zyctd-dangshen-bozhou-gansu-zhongtiao"
            )
        )
        assert config.primary_series_id == alternative.id
        assert config.display_order == 9
        assert config.public_visible is True


def test_apply_display_config_hides_entries_omitted_from_authoritative_list(
    seeded_display_database,
) -> None:
    apply_display_config(
        seeded_display_database,
        [
            DisplayEntry(
                "dangshen",
                "zyctd-dangshen-anguo-gansu-zhongtiao",
                1,
            ),
            DisplayEntry(
                "huangqi",
                "zyctd-huangqi-anguo-gansu-jiazhongtongge",
                2,
            ),
        ],
    )

    apply_display_config(
        seeded_display_database,
        [
            DisplayEntry(
                "dangshen",
                "zyctd-dangshen-anguo-gansu-zhongtiao",
                1,
            )
        ],
    )

    with seeded_display_database() as session:
        rows = session.execute(
            select(Herb.code, HerbDisplayConfig.public_visible)
            .join(HerbDisplayConfig, HerbDisplayConfig.herb_id == Herb.id)
            .order_by(Herb.code)
        ).all()
        assert rows == [("dangshen", True), ("huangqi", False)]


@pytest.mark.parametrize(
    ("entries", "message"),
    [
        (
            [
                DisplayEntry(
                    "dangshen",
                    "zyctd-dangshen-anguo-gansu-zhongtiao",
                    1,
                ),
                DisplayEntry(
                    "dangshen",
                    "zyctd-dangshen-bozhou-gansu-zhongtiao",
                    2,
                ),
            ],
            "duplicate herb_code: dangshen",
        ),
        (
            [
                DisplayEntry(
                    "dangshen",
                    "zyctd-dangshen-anguo-gansu-zhongtiao",
                    1,
                ),
                DisplayEntry(
                    "huangqi",
                    "zyctd-dangshen-anguo-gansu-zhongtiao",
                    2,
                ),
            ],
            "duplicate primary_series_code",
        ),
        (
            [
                DisplayEntry(
                    "dangshen",
                    "zyctd-dangshen-anguo-gansu-zhongtiao",
                    1,
                ),
                DisplayEntry(
                    "huangqi",
                    "zyctd-huangqi-anguo-gansu-jiazhongtongge",
                    1,
                ),
            ],
            "duplicate display_order: 1",
        ),
    ],
)
def test_apply_display_config_rejects_duplicate_authoritative_entries(
    seeded_display_database,
    entries: list[DisplayEntry],
    message: str,
) -> None:
    with pytest.raises(ValueError, match=message):
        apply_display_config(seeded_display_database, entries)

    with seeded_display_database() as session:
        assert session.scalar(select(func.count()).select_from(HerbDisplayConfig)) == 0


def test_repository_display_config_has_expected_entries_in_order() -> None:
    config_path = Path(__file__).parents[1] / "config" / "display.json"

    document = json.loads(config_path.read_text(encoding="utf-8"))

    market_rank = {"安国药市": 0, "亳州药市": 1, "荷花池药市": 2, "玉林药市": 3}
    additions = []
    for display_order, (herb_code, herb_name) in enumerate(
        [
            ("baishao", "白芍"),
            ("huanglian", "黄连"),
            ("jinyinhua", "金银花"),
            ("banlangen", "板蓝根"),
            ("lianqiao", "连翘"),
            ("huangqin", "黄芩"),
            ("jiegeng", "桔梗"),
            ("cangzhu", "苍术"),
            ("baizhi", "白芷"),
            ("niuxi", "牛膝"),
            ("shanyao", "山药"),
            ("shanzhuyu", "山茱萸"),
            ("zexie", "泽泻"),
            ("mudanpi", "牡丹皮"),
            ("xuanshen", "玄参"),
            ("tianma", "天麻"),
            ("sharen", "砂仁"),
            ("suanzaoren", "酸枣仁"),
            ("gouqizi", "枸杞子"),
            ("honghua", "红花"),
            ("duzhong", "杜仲"),
        ],
        start=10,
    ):
        series = load_series(config_path.parent / "herbs" / f"{herb_code}.json")
        assert all(item.herb == herb_name for item in series)
        primary = min(
            series,
            key=lambda item: (market_rank[item.market], item.series_id),
        )
        additions.append(
            {
                "herb_code": herb_code,
                "primary_series_code": primary.series_id,
                "display_order": display_order,
            }
        )

    assert len(document["herbs"]) == 30
    assert document == {"herbs": EXPECTED_DISPLAY_CONFIG + additions}

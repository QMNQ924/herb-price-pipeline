"""Build a separate 31-herb proxy mapping from the reviewed place evidence."""
import hashlib
import json
from datetime import datetime
from pathlib import Path

import pandas as pd

from herb_price_pipeline.external.config import load_production_areas

ROOT = Path(__file__).resolve().parents[1]
GEO = ROOT / "data/external/evidence/20261101/geocoding"
OUT = ROOT / "data/external/evidence/20261104"

# Fixed GeoNames selections checked against the provincial and city hierarchy.
PLACES = {
    "临朐县": ("临朐县", 1803364), "平邑县": ("平邑县", 1798634),
    "谯城区": ("谯城区", 1816234), "安国市": ("安国市", 1797401),
    "南陵县": ("南陵县驻地", 1799918), "太和县": ("太和县", 1793683),
    "喀喇沁旗": ("喀喇沁旗", 2036443), "巴林左旗": ("巴林左旗", 2036082),
    "桂平市": ("桂平市", 1809486), "温县": ("温县驻地", 1791405),
    "武陟县": ("武陟县驻地", 1800341), "围场满族蒙古族自治县": ("围场满族蒙古族自治县", 2034194),
    "卢氏县": ("卢氏县", 1801731), "佛坪县": ("佛坪县", 1786077),
    "彭州市": ("彭州市驻地", 1792916), "三台县": ("三台县", 1792692),
    "彭山区": ("彭山区", 1811277), "船山区": ("船山区", 1793900),
    "松潘县": ("松潘县", 1805754), "石柱土家族自治县": ("石柱南宾", 1800175),
    "巴东县": ("巴东县", 1788745), "中宁县": ("中宁县驻地", 1784344),
    "裕民县": ("裕民县驻地", 13293447),
}

def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))

def main():
    old = read(ROOT / "config/external/production_areas.json")
    mappings = {(m["herb"], m["origin"]): m for m in old["mappings"]}
    areas = {a["county"]: a for m in mappings.values() for a in m["areas"]}
    used_geocodes = {}
    for tag in ("a", "b"):
        research = read(ROOT / "docs/data" / f"weather-research-{tag}-20261101.json")
        for row in research["mappings"]:
            county = row["county"]
            if county not in areas:
                key, identifier = PLACES[county]
                path = GEO / (key + ".json")
                point, = [r for r in read(path)["results"] if r["id"] == identifier]
                assert point["country_code"] == "CN"
                expected_types = {"PPLS"} if county == "彭山区" else {"PPLA2", "PPLA3", "PPL"}
                assert point["feature_code"] in expected_types, (county, point["feature_code"])
                used_geocodes[county] = dict(point=point, evidence=str(path.relative_to(ROOT)),
                                              sha256=hashlib.sha256(path.read_bytes()).hexdigest())
                areas[county] = dict(
                    area_id=f"gn-{identifier}", province=row["province"], city=row["city"], county=county,
                    region_code=f"CN-GEONAMES-{identifier}", latitude=point["latitude"], longitude=point["longitude"],
                    coordinate_system="WGS84", coordinate_source_url=f"https://www.geonames.org/{identifier}/",
                    coordinate_retrieved_at=datetime.fromtimestamp(path.stat().st_mtime).date().isoformat(),
                    weight=1.0, mapping_precision="county_proxy",
                    mapping_basis="同省代表产县驻地或县内代表聚落。逐药材产区依据保留在 mapping_evidence。",
                    source_url=row["source_url"],
                )
            mappings[row["herb"], row["origin"]] = dict(
                herb=row["herb"], origin=row["origin"], status="resolved", reason=None,
                areas=[areas[county]], mapping_evidence=row,
            )
    prices = pd.read_csv(ROOT / "data/features/20261101T002920854526Z/weekly_features.csv",
                         usecols=["herb", "origin"])
    keys = set(zip(prices.herb, prices.origin))
    for herb, origin in keys - mappings.keys():
        assert origin in {"较广", "进口", "西南"}, (herb, origin)
        mappings[herb, origin] = dict(herb=herb, origin=origin, status="unresolved", areas=[],
                                       reason="报价产地标签无法定位到可核验的具体生产地点。")
    OUT.mkdir(parents=True, exist_ok=True)
    config = OUT / "production_areas.json"
    config.write_text(json.dumps(dict(mappings=[mappings[k] for k in sorted(keys)]),
                                 ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (OUT / "geocode_selection.json").write_text(json.dumps(used_geocodes, ensure_ascii=False, indent=2),
                                                encoding="utf-8")
    checked = load_production_areas(config)
    print("Mappings:", len(checked), "resolved:", sum(m.status == "resolved" for m in checked.values()),
          "unique areas:", len({a.area_id for m in checked.values() for a in m.areas}), flush=True)

if __name__ == "__main__":
    main()

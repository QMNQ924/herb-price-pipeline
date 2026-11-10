"""Cache WGS84 GeoNames candidates for independently sourced herb counties."""
import json
from pathlib import Path
import httpx

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/external/evidence/20261101/geocoding"
QUERIES = {
    "临朐县": "Linqu, Shandong", "平邑县": "Pingyi, Shandong",
    "谯城区": "Bozhou, Anhui", "安国市": "Anguo, Hebei",
    "南陵县": "Nanling, Anhui", "太和县": "Taihe, Anhui",
    "喀喇沁旗": "Jinshan, Inner Mongolia", "巴林左旗": "Lindong, Inner Mongolia",
    "桂平市": "Guiping, Guangxi", "温县": "Wenxian, Henan",
    "武陟县": "Wuzhi, Henan", "围场满族蒙古族自治县": "Weichang, Hebei",
    "卢氏县": "Lushi, Henan", "佛坪县": "Foping, Shaanxi",
    "彭州市": "Pengzhou, Sichuan", "三台县": "Santai, Sichuan",
    "彭山区": "Pengshan, Sichuan", "船山区": "Suining, Sichuan",
    "松潘县": "Songpan, Sichuan", "石柱土家族自治县": "Shizhu, Chongqing",
    "巴东县": "Badong, Hubei", "中宁县": "Zhongning, Ningxia",
    "裕民县": "Yumin, Xinjiang",
    "南陵县驻地": "Jishan, Anhui", "温县驻地": "Wenquan, Henan",
    "武陟县驻地": "Mucheng, Henan", "彭州市驻地": "Tianpeng, Sichuan",
    "石柱土家族自治县驻地": "Nanbin, Chongqing", "中宁县驻地": "Ning'an, Ningxia",
    "裕民县驻地": "Halabula, Xinjiang",
    "石柱南宾": "Nanbin",
}

def main():
    OUT.mkdir(parents=True, exist_ok=True)
    with httpx.Client(timeout=30, trust_env=False) as client:
        for county, query in QUERIES.items():
            path = OUT / (county + ".json")
            if not path.exists():
                response = client.get("https://geocoding-api.open-meteo.com/v1/search",
                                      params=dict(name=query, countryCode="CN", count=20, language="en"))
                response.raise_for_status()
                path.write_bytes(response.content)
                path.with_suffix(".url.txt").write_text(str(response.url), encoding="utf-8")
            payload = json.loads(path.read_bytes())
            print(county, [(r["id"], r["name"], r["feature_code"], r.get("admin2"), r["latitude"], r["longitude"])
                           for r in payload.get("results", [])], flush=True)

if __name__ == "__main__":
    main()

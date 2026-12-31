"""Freeze a local, retrospective alert census and export stand-alone review pages."""
import argparse
import csv
import json
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from datetime import date, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

from herb_price_pipeline.api.quality import CATALOG
from herb_price_pipeline.api.pricing import ObservationPoint
from herb_price_pipeline.analysis.alert_validation import build_cases, blind, metrics

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "web/src/alert-study"


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":"))


def save_csv(path, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)


def freeze(end, out):
    start = end - timedelta(days=89)
    with closing(sqlite3.connect((ROOT / "data/live/market.sqlite3").as_uri()+"?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        catalog = [dict(r) for r in db.execute(CATALOG + " AND d.code='zyctd' ORDER BY s.id")]
        ids = {r["series_id"] for r in catalog}
        history = defaultdict(list)
        for r in db.execute("""SELECT series_id,quote_date,source_price FROM price_observation
             WHERE quote_date BETWEEN ? AND ? ORDER BY series_id,quote_date""",
                            (str(start-timedelta(days=90)), str(end))):
            if r[0] in ids:
                history[r[0]].append(ObservationPoint(date.fromisoformat(r[1]), Decimal(str(r[2]))))
    if not ids or any(not history[i] or history[i][-1].quote_date != end for i in ids):
        raise ValueError("incomplete cutoff")
    cases, evaluated = build_cases(catalog, history, start, end)
    observed = [r for r in cases if r["after"] is not None]
    meta = dict(start=str(start), end=str(end), rule="daily-returns-v1", series=len(ids),
                evaluated=evaluated, changes=len(cases), eligible=len(observed),
                hits=sum(r["hit"] for r in cases), levels=dict(Counter(r["level"] for r in cases)),
                outcomes=dict(Counter(r["state"] for r in cases)),
                retention=metrics((r["hit"], r["state"] == "retained") for r in observed),
                persistent=metrics((r["hit"], r["persistent"]) for r in observed))
    meta["batch"] = sha256(encode([meta, cases]).encode()).hexdigest()[:20]
    out.mkdir(parents=True, exist_ok=False)
    (out / "summary.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf8")
    (out / "cases.json").write_text(encode(cases), encoding="utf8")
    details = []
    for case in cases:
        r = {k:val for k,val in case.items() if k not in ("history","peers","rules")}
        for key, truth in [("retention", r["state"]=="retained"), ("persistent", r["persistent"])]:
            r[key+"_result"] = (("T" if r["hit"] == truth else "F") + ("P" if r["hit"] else "N")
                                if r["after"] is not None else r["state"])
        details.append(dict(**r, rules="+".join(case["rules"])))
    save_csv(out / "objective.csv", details)
    groups = []
    for field in ("market", "herb", "level"):
        for value in sorted({r[field] for r in cases}):
            block = [r for r in observed if r[field] == value]
            groups.append(dict(field=field, value=value, **metrics((r["hit"], r["persistent"]) for r in block)))
    save_csv(out / "persistent_groups.csv", groups)
    digests = {p.name: sha256(p.read_bytes()).hexdigest() for p in sorted(out.iterdir())}
    (out / "manifest.json").write_text(encode(digests), encoding="utf8")
    print(meta)


def render(source, dest):
    for name, sha in json.loads((source / "manifest.json").read_text("utf8")).items():
        if sha256((source / name).read_bytes()).hexdigest() != sha:
            raise ValueError("changed study file: "+name)
    cases = json.loads((source / "cases.json").read_text("utf8"))
    meta = json.loads((source / "summary.json").read_text("utf8"))
    dest.mkdir(parents=True, exist_ok=False)
    for role in ["A", "B", "organizer"]:
        if role == "organizer":
            data = dict(role=role, meta=meta, cases=cases)
            script = "organizer.js"
            filename = "03_评价与争议复核.html"
        else:
            order = sorted(cases, key=lambda r: sha256(f"{r['code']}|{r['day']}|{role}".encode()).digest())
            data = dict(role=role, meta={k:meta[k] for k in ("start","end","batch")}, cases=list(map(blind,order)))
            script = "annotate.js"
            filename = ("01" if role=="A" else "02") + "_独立盲审" + role + ".html"
        page = (ASSETS / "template.html").read_text("utf8")
        code = "\n".join((ASSETS / f).read_text("utf8") for f in ["shared.js", script])
        page = page.replace("/*SCRIPT*/", code).replace("/*PAYLOAD*/", encode(data).replace("<", "\\u003c"))
        (dest / filename).write_text(page, encoding="utf8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--end", type=date.fromisoformat)
    parser.add_argument("--study", type=Path, required=True)
    parser.add_argument("--export", type=Path)
    args = parser.parse_args()
    if args.end:
        freeze(args.end, args.study)
    if args.export:
        render(args.study, args.export)

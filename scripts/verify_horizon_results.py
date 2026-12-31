"""Independently recompute metrics and paired monthly wins from sealed forecasts."""
import argparse
from collections import Counter, defaultdict
import csv
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import math
from pathlib import Path
from statistics import mean


def check(condition, message):
    if not condition:
        raise ValueError(message)


def read(path):
    with path.open(encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def verify(folder):
    meta = json.loads((folder / "manifest.json").read_text("utf8"))
    for name, digest in meta["sha256"].items():
        check(sha256((folder / name).read_bytes()).hexdigest() == digest, name)
    return meta


def direction(delta):
    return int(delta > 1e-8) - int(delta < -1e-8)


def metrics(rows):
    actual = [a for a, _, _ in rows]
    avg = mean(actual)
    err = [abs(p-a) for a, p, _ in rows]
    denom = sum((a-avg)**2 for a in actual)
    return dict(n=len(rows), mae=mean(err), rmse=math.sqrt(mean(e*e for e in err)),
                mape=100*mean(e/a for e, a in zip(err, actual)),
                da=100*mean(direction(a-b) == direction(p-b) for a, p, b in rows),
                r2=1-sum(e*e for e in err)/denom if denom else None)


def verify_results(base, study, fusion, out):
    ext, data = verify(base), verify(study)
    verify(fusion)
    check(data["baseline_hash"] == sha256((base / "manifest.json").read_bytes()).hexdigest(), "base")
    check(ext["parent_hash"] == sha256((fusion / "manifest.json").read_bytes()).hexdigest(), "source")
    prices = {(r["code"], r["month"]): float(r["price"]) for r in read(fusion / "inputs/primary_months.csv")}
    def match(code, month, value):
        check(abs(prices[code, month] - float(value)) < 1e-7, (code, month, value))

    diagnostics = read(base / "model_diagnostics.csv") + json.loads((base / "fit_diagnostics.json").read_text("utf8"))
    for r in diagnostics:
        check(r["train_end_month"] <= r["origin_month"] and r["status"] == "ok", "rolling leakage or failure")
    fits = read(study / "training_cutoffs.csv")
    check(len(fits) == 30 and max(r["train_end"] for r in fits) <= "2025-12", "fixed leakage")
    results, counts = [], {}
    for mode in ("rolling", "fixed"):
        table = defaultdict(dict)
        for row in read(study / (mode + ".csv")):
            code, target, h, model = (row[k] for k in ["code", "target", "h", "model"])
            match(code, row["origin"], row["base"])
            match(code, target, row["actual"])
            check(int(target[5:])-int(row["origin"][5:]) == int(h) and
                  target[:4] == row["origin"][:4] == "2026", "horizon")
            values = tuple(float(row[k]) for k in ("actual", "prediction", "base"))
            for period in (["november"] if target == "2026-11" else
                           ["replay", "matched"] if target >= "2026-04" else ["replay"]):
                block = table[period, row["group"], h, model]
                check((target, code) not in block, "duplicate")
                block[target, code] = values
        reports = read(study / mode / "comparison.csv")
        check(len(reports) == len(table), "comparison coverage")
        for r in reports:
            key = tuple(r[k] for k in ("period", "group", "h", "model"))
            block = table[key]
            ref = table[key[:3]+("both",)]
            check(block.keys() == ref.keys(), "unpaired")
            for name, val in metrics(list(block.values())).items():
                check(not r[name] if val is None else abs(float(r[name])-val) < 1e-8, (key, name))
            if key[0] != "matched" or key[-1] == "both":
                continue
            changes = []
            for month in sorted({m for m, _ in block}):
                sample = [k for k in block if k[0] == month]
                def month_mape(source):
                    return metrics([source[k] for k in sample])["mape"]
                changes.append(month_mape(ref)-month_mape(block))
            results.append(dict(design=mode, group=key[1], h=key[2], reference=key[3],
                                months=len(changes), wins=sum(d < -1e-8 for d in changes),
                                ties=sum(abs(d) <= 1e-8 for d in changes),
                                mean_delta_pp=mean(changes), min_delta_pp=min(changes), max_delta_pp=max(changes)))
        counts[mode] = len(reports)
    future = read(study / "issued.csv")
    identities = set()
    for r in future:
        stamp = datetime.fromisoformat(r["issued"]).astimezone(timezone(timedelta(hours=8)))
        check(r["origin"] < stamp.strftime("%Y-%m") < r["target"], "late issue")
        match(r["code"], r["origin"], r["base"])
        identities.add((r["code"], r["target"], r["model"]))
    check(len(future) == len(identities) == 472, "prospective coverage")
    out.mkdir(parents=True, exist_ok=False)
    with (out / "monthly_wins.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=results[0])
        writer.writeheader()
        writer.writerows(results)
    summary = dict(status="pass", rolling_fits=len(diagnostics), fixed_audits=len(fits),
                   verified_metrics=counts, issued_by_target=Counter(r["target"] for r in future),
                   issued_sha256=data["sha256"]["issued.csv"])
    (out / "verification.json").write_text(json.dumps(summary, indent=2), encoding="utf8")
    print(summary)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("base", "study", "fusion", "out"):
        parser.add_argument("--"+name, type=Path, required=True)
    verify_results(**vars(parser.parse_args()))

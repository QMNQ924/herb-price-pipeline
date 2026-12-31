"""Recalculate local benchmark results from raw logs without third-party packages."""
import argparse
import csv
import json
from math import ceil
from pathlib import Path
from statistics import mean


def read(path):
    with path.open(encoding="utf8", newline="") as fp:
        return list(csv.DictReader(fp))


def save(path, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        table = csv.DictWriter(f, fieldnames=list(rows[0]))
        table.writeheader()
        table.writerows(rows)


def percentile(values, p):
    return sorted(values)[ceil(len(values)*p)-1] if values else None


def stats(rows, lo, hi):
    sample = [r for r in rows if lo <= float(r["start_s"]) < hi]
    completed = [r for r in rows if lo <= float(r["end_s"]) < hi]
    lat = [float(r["ms"]) for r in sample]
    good = [float(r["ms"]) for r in sample if r["status"] == "ok"]
    success = sum(r["status"] == "ok" for r in completed)
    timeout = sum(r["status"] == "timeout" for r in sample)
    return dict(n=len(sample), ok=len(good), errors=len(sample)-len(good), timeouts=timeout,
                error_pct=100*(len(sample)-len(good))/len(sample) if sample else None,
                finished=len(completed), succeeded=success, rps=len(completed)/(hi-lo),
                goodput=success/(hi-lo), avg_ms=mean(lat) if lat else None,
                p50=percentile(lat, .5), p95=percentile(lat, .95), p99=percentile(lat, .99),
                max_ms=max(lat, default=None), ok_p95=percentile(good, .95),
                ok_avg=mean(good) if good else None)


def monitor(records, lo, hi):
    samples = [r for r in records if lo < int(r["second"]) <= hi]
    assert [int(r["second"]) for r in samples] == list(range(lo+1, hi+1))
    result = {}
    for key in ("cpu", "rss", "private", "threads", "handles", "client_cpu", "client_rss",
                "host_cpu", "host_memory", "available", "lag_ms", "active"):
        values = [float(r[key]) for r in samples]
        result[key] = mean(values)
        result[key+"_max"] = max(values)
        result[key+"_min"] = min(values)
    return result


def summarize(folder, dest):
    meta = json.loads((folder/"metadata.json").read_text(encoding="utf8"))
    phases, endpoints, windows = [], [], []
    for name, users, warm, seconds in meta["plan"]:
        path = folder/name
        rows = read(path/"requests.csv")
        records = read(path/"resources.csv")
        assert len(records) == warm+seconds
        assert {int(r["vu"]) for r in rows} == set(range(users))
        last = {}
        for row in rows:
            a, b = float(row["start_s"]), float(row["end_s"])
            assert -warm <= a < b and a < seconds and last.get(row["vu"], -warm) <= a
            assert abs((b-a)*1000-float(row["ms"])) < .001
            assert row["endpoint"] in meta["routes"]
            assert row["status"] != "ok" or (row["http"] == "200" and int(row["bytes"]) > 0)
            last[row["vu"]] = b
        assert min(last.values()) >= seconds-.01
        head = dict(phase=name, users=users, seconds=seconds)
        total = dict(**head, **stats(rows, 0, seconds), **monitor(records, 0, seconds))
        parts = [dict(**head, endpoint=k, **stats([r for r in rows if r["endpoint"] == k], 0, seconds))
                 for k in meta["routes"]]
        for key in ("n", "errors", "ok", "timeouts", "finished", "succeeded"):
            assert total[key] == sum(p[key] for p in parts)
        phases.append(total)
        endpoints.extend(parts)
        if name == "soak":
            for lo in range(0, seconds, 30):
                hi = min(lo+30, seconds)
                windows.append(dict(start=lo, end=hi, **stats(rows, lo, hi), **monitor(records, lo, hi)))
        print(name, {k:round(v, 3) if v is not None else None for k,v in total.items()
                     if k in ["n","errors","timeouts","goodput","cpu","rss_max","available_min","ok_p95"]})
    dest.mkdir(exist_ok=True, parents=True)
    for fname, items in [("phases", phases), ("endpoints", endpoints), ("soak_30s", windows)]:
        if items:
            save(dest/(fname+".csv"), items)
    (dest/"summary.json").write_text(json.dumps(
        dict(phases=phases, endpoints=endpoints, windows=windows), indent=2), encoding="utf8")
    return phases, endpoints, windows


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("folder", type=Path)
    ap.add_argument("dest", type=Path)
    args = ap.parse_args()
    summarize(args.folder, args.dest)

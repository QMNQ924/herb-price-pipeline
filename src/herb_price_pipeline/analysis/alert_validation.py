"""Census of evaluable price changes, with blinded evidence and distinct future outcomes."""
from datetime import timedelta
from decimal import Decimal
from hashlib import sha256

from herb_price_pipeline.api.anomalies import detect_anomalies, REFERENCE_DAYS, MIN_REFERENCE_COUNT
from herb_price_pipeline.api.anomaly_report import assess


def ratio(n, d):
    return n/d if d else None


def metrics(pairs):
    """Pairs are (alarm, reference positive). Undefined rates stay absent."""
    tp = fp = tn = fn = 0
    for hit, positive in pairs:
        if type(hit) is not bool or type(positive) is not bool:
            raise ValueError("unknown outcome")
        tp += hit and positive
        fp += hit and not positive
        tn += not hit and not positive
        fn += not hit and positive
    n = tp + fp + tn + fn
    return dict(n=n, tp=tp, fp=fp, tn=tn, fn=fn, accuracy=ratio(tp+tn, n),
                precision=ratio(tp, tp+fp), recall=ratio(tp, tp+fn),
                f1=ratio(2*tp, 2*tp+fp+fn), fpr=ratio(fp, fp+tn), fdr=ratio(fp, tp+fp))


def blind(row):
    return {k: row[k] for k in ("id", "day", "herb", "market", "origin", "specification",
                                "previous", "price", "change", "history", "peers")}


def build_cases(catalog, histories, start, end):
    prices = {}
    for item in catalog:
        sid = item["series_id"]
        points = histories[sid]
        series = {p.quote_date: p.price for p in points}
        if len(series) != len(points) or any(not p.is_finite() or p <= 0 for p in series.values()):
            raise ValueError("duplicate or invalid observation")
        prices[sid] = series
    records, total = [], 0
    for item in catalog:
        sid = item["series_id"]
        series = prices[sid]
        events, count, _, _ = detect_anomalies(histories[sid], start, end)
        alerts = {e.date: e for e in events}
        days = {d for d in series if d-timedelta(days=1) in series}
        valid = {d for d in days if start <= d <= end and
                 sum(d-timedelta(days=j) in days for j in range(1, REFERENCE_DAYS+1)) >= MIN_REFERENCE_COUNT}
        if count != len(valid) or not set(alerts) <= valid:
            raise ValueError("coverage mismatch")
        total += count
        comparable = [r for r in catalog if r["market"] != item["market"] and all(
            r[k] == item[k] for k in ("source", "herb", "origin", "specification", "unit_status"))]
        for d in sorted(valid):
            before, current = series[d-timedelta(days=1)], series[d]
            delta = current-before
            if not delta:
                continue
            change = delta/before*100
            event = alerts.get(d)
            due = d+timedelta(days=7)
            after = series.get(due) if due <= end else None
            state = "pending" if due > end else "missing"
            persistent = None
            if after is not None:
                same = (after-before)*delta > 0
                state = "retained" if same and abs(after-before)*2 >= abs(delta) else "faded"
                persistent = same and abs(after-before)*100 >= before*Decimal(5)
            history = [float(series[t]) if t in series else None
                       for t in (d-timedelta(days=j) for j in range(30, 0, -1))]
            peers = []
            for r in comparable:
                remote = prices[r["series_id"]]
                if d in remote and d-timedelta(days=1) in remote:
                    peers.append(dict(market=r["market"], previous=float(remote[d-timedelta(days=1)]),
                                      price=float(remote[d])))
            code = item["code"]
            records.append(dict(id=sha256(f"{code}|{d}".encode()).hexdigest()[:16],
                                code=code, series_id=sid, day=d.isoformat(), herb=item["herb"],
                                market=item["market"], origin=item["origin"], specification=item["specification"],
                                previous=float(before), price=float(current), change=float(change),
                                history=history, peers=peers, hit=event is not None,
                                rules=event.rules if event else [],
                                level=assess(event, series, sid).level if event else "none",
                                due=due.isoformat(), after=float(after) if after is not None else None,
                                state=state, persistent=persistent))
    if len({r["id"] for r in records}) != len(records):
        raise ValueError("case id collision")
    return records, total

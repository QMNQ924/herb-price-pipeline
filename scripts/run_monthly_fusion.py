"""Run an isolated, append-only monthly study. No production writes."""
from __future__ import annotations

import argparse
from contextlib import closing
from datetime import datetime, timezone, timedelta
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys

for k in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS"):
    os.environ[k] = "1"

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from herb_price_pipeline.training import monthly_fusion as mf  # noqa: E402

DATA = ROOT / "data"
OLD = DATA / "monthly_lstm/20261110-verified"
WEATHER = DATA / "external/processed/weather/20261104T073359172896Z/daily_weather.csv"
AREAS = DATA / "external/evidence/20261104/production_areas.json"
POLICY = ROOT / "config/external/policy_events.csv"
INDEX = ROOT / "config/external/industry_zyctd200.csv"
BJ = timezone(timedelta(hours=8))
SEEDS = (17, 47, 91)
LOCAL = ["ret1", "ret3", "yoy", "mean3", "vol3", "sin", "cos"]
PEERS = ["peer_a", "peer_b"]
SOURCES = ["yt1998_daily", "kmzyw_monthly", "kmzyw_daily"]
INDUSTRY = ["industry"]
EXT = ["temp", "rain", "direct", "context"]
BLOCKS = {"own": LOCAL, "peers": PEERS, "industry": INDUSTRY, "sources": SOURCES}
MASKS = {"full": [], "no_peers": PEERS, "no_index": INDUSTRY,
         "no_sources": SOURCES, "local": PEERS + INDUSTRY + SOURCES}


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def save(d, path):
    d.to_csv(path, index=False, encoding="utf-8-sig", float_format="%.15g")


def write(obj, path):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf8")


def primary(db, before):
    q = pd.read_sql("""SELECT s.series_code code, o.quote_date date, o.source_price price
        FROM price_series s JOIN price_observation o ON s.id=o.series_id
        JOIN data_source d ON s.source_id=d.id WHERE d.code='zyctd' AND s.enabled=1
        ORDER BY 1,2""", db)
    return mf.complete_months(q, before)


def snapshot(folder, before):
    with closing(sqlite3.connect((DATA/"live/market.sqlite3").as_uri()+"?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        catalog = pd.read_sql("""SELECT s.series_code code,h.name herb,m.name market,r.name origin,
            sp.name spec,s.unit_status, c.primary_series_id IS NOT NULL is_primary
            FROM price_series s JOIN data_source d ON s.source_id=d.id
            JOIN herb h ON s.herb_id=h.id JOIN market m ON s.market_id=m.id
            JOIN region r ON s.origin_region_id=r.id JOIN herb_specification sp ON s.specification_id=sp.id
            LEFT JOIN herb_display_config c ON s.id=c.primary_series_id AND c.public_visible=1
            WHERE d.code='zyctd' AND s.enabled=1 ORDER BY code""", db)
        quotes = primary(db, before)
    with closing(sqlite3.connect((DATA/"daily_sources/public.sqlite3").as_uri()+"?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        identities = pd.read_sql("SELECT * FROM catalog ORDER BY code", db)
        daily = pd.read_sql("""SELECT code,period date,price FROM quotes JOIN catalog USING(id)
                               WHERE frequency='daily' ORDER BY 1,2""", db)
        monthly = pd.read_sql("""SELECT code,period month,price FROM quotes JOIN catalog USING(id)
                                 WHERE frequency='monthly' AND partial=0 AND period<? ORDER BY 1,2""",
                              db, params=[before])
    series = pd.concat([mf.complete_months(daily, before).drop(columns="days"), monthly])
    others = series.merge(identities, on="code", validate="m:1")
    others["source"] = others.source + "_" + others.frequency
    if set(others.source) != set(SOURCES) or len(others) != len(series):
        raise ValueError("missing source or identity")
    save(others, folder/"external_months.csv")
    save(quotes, folder/"primary_months.csv")
    save(catalog, folder/"catalog.csv")
    if digest(OLD/"predictions.csv") != json.loads((OLD/"manifest.json").read_text("utf8"))["artifacts_sha256"]["predictions.csv"]:
        raise ValueError("historical predictions changed")
    for path in [WEATHER, AREAS, POLICY, INDEX, OLD/"predictions.csv"]:
        shutil.copyfile(path, folder/path.name)


def climate(folder):
    weather = pd.read_csv(folder/WEATHER.name)
    weather["month"] = pd.PeriodIndex(weather.weather_date, freq="M")
    if weather.duplicated(["area_id", "weather_date"]).any():
        raise ValueError("duplicate weather days")
    monthly = weather.groupby(["area_id", "month"]).agg(
        temp=("temperature_mean_c", "mean"), rain=("precipitation_mm", "sum"),
        temp_n=("temperature_mean_c", "count"), rain_n=("precipitation_mm", "count")).reset_index()
    full = monthly.month.dt.days_in_month
    monthly = monthly[(monthly.temp_n == full) & (monthly.rain_n == full)]
    areas = json.loads((folder/AREAS.name).read_text("utf8"))["mappings"]
    loc = {(a["herb"], a["origin"]): a["areas"][0]["area_id"]
           for a in areas if a["status"] == "resolved" and len(a["areas"]) == 1}
    return loc, monthly.set_index(["area_id", "month"])[["temp", "rain"]]


def assemble(folder, out, months):
    old = pd.read_csv(folder/"predictions.csv")
    core = sorted(old.series_id.unique())
    cat = pd.read_csv(folder/"catalog.csv").set_index("code")
    core_herbs = set(cat.loc[core].herb)
    other = cat[(cat.is_primary == 1) & ~cat.herb.isin(core_herbs)].index.tolist()
    if len(core) != 8 or len(core_herbs) != 8 or cat.loc[core + other].herb.duplicated().any():
        raise ValueError("invalid group assignment")
    raw = pd.read_csv(folder/"primary_months.csv")
    px = raw.pivot(index="month", columns="code", values="price")[core + other]
    px.index = pd.PeriodIndex(px.index, freq="M")
    px = px.reindex(months)
    peers = mf.pick_peers(px, core)
    write(peers, out/"peers.json")
    sources = mf.source_returns(pd.read_csv(folder/"external_months.csv"))
    save(sources.reset_index(), out/"source_returns.csv")
    idx = mf.index_change(pd.read_csv(folder/INDEX.name), months)
    events = pd.read_csv(folder/POLICY.name)
    areas, climate_data = climate(folder)
    frames = []
    for code in px:
        herb, origin = cat.loc[code, ["herb", "origin"]]
        f = mf.local_features(px[code])
        f["industry"] = idx
        for src in SOURCES:
            try:
                series = sources.loc[(src, herb), "change"]
                f[src] = series.reindex(months.astype(str)).to_numpy()
            except KeyError:
                f[src] = np.nan
        for col, peer in zip(PEERS, peers.get(code, [None, None])):
            f[col] = np.log(px[peer]).diff() if peer else np.nan
        area = areas.get((herb, origin))
        f[["temp", "rain"]] = climate_data.loc[area].reindex(months) if area else np.nan
        f[["direct", "context"]] = mf.policy_features(events, herb, origin, months)
        f["next_return"] = np.log(px[code]).diff().shift(-1)
        frames.append(f.assign(code=code, herb=herb, area=area, month=months.astype(str),
                               price=px[code], group="core" if code in core else "transfer"))
    panel = pd.concat(frames, ignore_index=True)
    save(panel, out/"features.csv")
    save(panel.groupby(["group", "herb", "code"])[LOCAL+PEERS+INDUSTRY+SOURCES+EXT+["price"]]
         .count().reset_index(), out/"coverage.csv")
    return panel, old, peers


def design(panel, peers):
    records, sequences = [], []
    names = LOCAL + PEERS + INDUSTRY + SOURCES
    # Missing external returns are neutral with explicit missing indicators.
    optional = INDUSTRY + SOURCES + ["yoy"]
    columns = names + [k+"_missing" for k in optional]
    for code, part in panel.groupby("code"):
        if code not in peers:
            continue
        p = part.copy()
        p.index = pd.PeriodIndex(p.month, freq="M")
        x = p[names].copy()
        for k in optional:
            x[k+"_missing"] = x[k].isna().astype(float)
            x[k] = x[k].fillna(0.)
        for h in (1, 2, 3):
            for i, seq in mf.windows(p.price, x, h):
                target = p.index[i]+h
                records.append(dict(code=code, herb=p.herb.iloc[0], group=p.group.iloc[0],
                                    origin=str(p.index[i]), target=str(target), h=h,
                                    base=p.price.iloc[i], actual=p.price.get(target, np.nan),
                                    seasonal=p.price.iloc[i+h-12], mean=p.price.iloc[i-2:i+1].mean()))
                sequences.append(seq)
    return pd.DataFrame(records), np.stack(sequences), columns


def run_models(panel, old, peers, out):
    import torch
    from sklearn.linear_model import Ridge

    rows, x, names = design(panel, peers)
    predictions, audit = [], []
    write(dict(channels=names, masks=MASKS, seeds=SEEDS, window=6, epochs=32,
               core=sorted(rows.loc[rows.group == "core", "code"].unique().tolist())),
          out/"protocol.json")
    weights = out/"weights"
    weights.mkdir()
    latest = panel.month.max()
    origins = sorted(rows.loc[(rows.origin >= "2026-01") & (rows.actual.notna() |
                          (rows.origin == latest)), "origin"].unique())
    for origin in origins:
        for h in [1, 2, 3]:
            test = (rows.origin == origin) & (rows.h == h) & (rows.actual.notna() | (origin == latest))
            if not test.any():
                continue
            train = mf.train_mask(rows, origin, h)
            past, unseen = rows[train], rows[test].copy()
            if set(past.herb) & set(rows[rows.group == "transfer"].herb) or past.target.max() > origin:
                raise ValueError("training leakage")
            y = np.log(past.actual.to_numpy()/past.base.to_numpy())
            joint = np.concatenate([x[train], x[test]])
            n = len(y)
            z = mf.standardize(joint, n, [])
            ridge = Ridge(alpha=100).fit(z[:n].reshape(n, -1), y)
            pred = dict(last_value=unseen.base, seasonal=unseen.seasonal, mean3=unseen["mean"],
                        ridge=unseen.base*np.exp(ridge.predict(z[n:].reshape(len(unseen), -1))))
            fit = dict(origin=origin, h=h, n=n, training_end=past.target.max(), train_herbs=past.herb.nunique(),
                       test_n=len(unseen), first_train=past.origin.min())
            audit.append(fit)
            if origin == latest:
                scale = joint[:n].std(axis=(0, 1))
                np.savez(weights/f"inputs_h{h}.npz", x=joint[n:], base=unseen.base.to_numpy(),
                         codes=unseen.code.to_numpy(str), center=joint[:n].mean(axis=(0, 1)),
                         scale=np.where(scale > 1e-8, scale, 1.))
            for model, exclude in MASKS.items():
                masked = [i for i, k in enumerate(names) if k.removesuffix("_missing") in exclude]
                data = mf.standardize(joint, n, masked)
                runs = []
                for seed in SEEDS:
                    ret, state = mf.lstm(data, y, seed)
                    runs.append(unseen.base.to_numpy()*np.exp(ret))
                    if origin == latest:
                        torch.save(dict(**state, masked=masked, seed=seed),
                                   weights/f"{model}_h{h}_s{seed}.pt")
                pred[model] = np.mean(runs, axis=0)
                for seed, run in zip(SEEDS, runs):
                    pred[f"{model}_s{seed}"] = run
            for model, values in pred.items():
                predictions.append(unseen.assign(model=model, prediction=values))
        print("Completed", origin, flush=True)
    d = pd.concat(predictions, ignore_index=True).drop(columns=["seasonal", "mean"])
    save(pd.DataFrame(audit), out/"fit_audit.csv")
    save(d[d.actual.isna()], out/"future_candidates.csv")
    back = d[d.actual.notna()].copy()
    back["period"] = np.where(back.target <= "2026-10", "replay", "november")
    ref = mf.reference_rows(old)
    for h in (1, 3):
        matching = back[(back.h == h) & (back.group == "core") & (back.period == "replay")]
        base = matching[matching.model == "full"]
        for _, g in ref[ref.h == h].groupby("model"):
            mf.check_reference(g, base)
    ref["model"] = "frozen_" + ref.model
    ref = ref.assign(group="core", period="replay")[back.columns]
    result = pd.concat([back, ref], ignore_index=True)
    save(result, out/"predictions.csv")
    groups = ["period", "group", "h", "model"]
    scores = [dict(zip(groups, key), **mf.metrics(frame)) for key, frame in result.groupby(groups)]
    save(pd.DataFrame(scores), out/"comparison.csv")
    per_series = [dict(zip(groups+["herb"], key), **mf.metrics(frame))
                  for key, frame in result[result.period == "replay"].groupby(groups+["herb"])]
    save(pd.DataFrame(per_series), out/"by_herb.csv")
    return d[d.actual.isna()].copy()


def impacts(panel, out):
    from sklearn.ensemble import RandomForestRegressor
    # Explanatory study only. Target is next month's log return.
    groups = dict(own=LOCAL, industry=INDUSTRY, quotes=SOURCES,
                  weather=["temp", "rain"], policy=["direct", "context"])
    keys = sum(groups.values(), [])
    tab = panel.dropna(subset=LOCAL + ["next_return"]).copy()
    train, test = tab[tab.month < "2025-01"], tab[tab.month >= "2025-01"]
    test = test.reset_index(drop=True)
    x = train[keys]
    medians = x.median().fillna(0)
    def transformed(frame):
        return pd.concat([frame[keys].fillna(medians), frame[keys].isna().astype(float).add_suffix("_na")], axis=1)
    rf = RandomForestRegressor(n_estimators=200, min_samples_leaf=10, max_features=.7,
                               n_jobs=1, random_state=47)
    rf.fit(transformed(train), train.next_return)
    actual = test.next_return.to_numpy()
    def error(x):
        return 100 * np.abs(actual - rf.predict(transformed(x)))
    base = error(test)
    save(test[["month", "herb", "next_return"]].assign(predicted=rf.predict(transformed(test))),
         out/"factor_predictions.csv")
    effects = []
    for group, cols in groups.items():
        # Rotate each herb's calendar as a block. Keep all series aligned on shared shifts.
        date_lookup = panel.set_index(["code", "month"])[cols]
        calendar = sorted(test.month.unique())
        shifts = []
        for shift in range(1, len(calendar)):
            donor = test.month.map(dict(zip(calendar, np.roll(calendar, shift))))
            changed = test.copy()
            changed[cols] = date_lookup.reindex(pd.MultiIndex.from_arrays([test.code, donor])).to_numpy()
            shifts.append(error(changed).mean() - base.mean())
        effects.append(dict(group=group, train=len(train), test=len(test), n_herbs=test.herb.nunique(),
                            covered_train=int(train[cols].notna().any(axis=1).sum()),
                            varying_train=",".join(k for k in cols if train[k].nunique() > 1),
                            nonzero_test=int((test[cols].fillna(0) != 0).any(axis=1).sum()),
                            base_mae_pp=base.mean(), delta_mae_pp=np.mean(shifts),
                            min_delta=min(shifts), max_delta=max(shifts)))
    save(pd.DataFrame(effects), out/"factor_importance.csv")
    stats = []
    for source, herb, sub in ((src, herb, sub) for src in SOURCES+INDUSTRY
                              for herb, sub in panel.groupby("herb")):
        pair = sub.dropna(subset=["ret1", source])
        corr = pair.ret1.corr(pair[source]) if len(pair) >= 6 and min(pair.ret1.std(), pair[source].std()) > 0 else np.nan
        stats.append(dict(source=source, herb=herb, n=len(pair), correlation=corr))
    save(pd.DataFrame(stats), out/"external_alignment.csv")



def seal(folder, meta):
    meta["sha256"] = {p.relative_to(folder).as_posix(): digest(p)
                      for p in sorted(folder.rglob("*")) if p.is_file()}
    write(meta, folder/"manifest.json")


def verify(folder):
    meta = json.loads((folder/"manifest.json").read_text("utf8"))
    for name, sha in meta["sha256"].items():
        if digest(folder/name) != sha:
            raise ValueError(f"content changed: {name}")
    return meta


def main():
    import torch
    import sklearn
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--replay", type=Path)
    mode.add_argument("--score", type=Path)
    args = parser.parse_args()
    now = datetime.now(BJ)
    before = now.strftime("%Y-%m")
    out = args.output.resolve()
    out.mkdir(exist_ok=False, parents=True)
    if args.score:
        meta = verify(args.score)
        issued = pd.read_csv(args.score/"issued.csv")
        with closing(sqlite3.connect((DATA/"live/market.sqlite3").as_uri()+"?mode=ro", uri=True)) as db:
            actual = primary(db, before)
        scored = mf.score_issued(issued, actual, now.date())
        save(scored, out/"follow_up.csv")
        keys = ["group", "target", "h", "model"]
        summary = [dict(zip(keys, k), **mf.metrics(g))
                   for k, g in scored[scored.status == "scored"].groupby(keys)]
        if summary:
            save(pd.DataFrame(summary), out/"scores.csv")
        seal(out, dict(as_of=now.isoformat(), original=meta["created"],
                       issued_hash=meta["sha256"]["issued.csv"]))
        print(scored.status.value_counts())
        return
    inputs = out/"inputs"
    if args.replay:
        meta = verify(args.replay)
        before = meta["before"]
        if out.is_relative_to(args.replay.resolve()):
            raise ValueError("must replay outside original batch")
        shutil.copytree(args.replay/"inputs", inputs)
    else:
        inputs.mkdir()
        snapshot(inputs, before)
    for path in [Path(__file__), Path(mf.__file__)]:
        shutil.copyfile(path, out/path.name)
    months = pd.period_range("2020-01", pd.Period(before, "M")-1, freq="M")
    panel, old, peers = assemble(inputs, out, months)
    impacts(panel, out)
    candidates = run_models(panel, old, peers, out)
    finished = datetime.now(BJ)
    if not args.replay:
        issued = candidates[candidates.target > finished.strftime("%Y-%m")].drop(columns="actual")
        if issued.empty:
            raise ValueError("no eligible future forecasts")
        save(issued.assign(issued=finished.isoformat()), out/"issued.csv")
    seal(out, dict(created=finished.isoformat(), before=before, replay=bool(args.replay),
                   python=sys.version, torch=str(torch.__version__), sklearn=sklearn.__version__,
                   numpy=np.__version__, pandas=pd.__version__))
    verify(out)


if __name__ == "__main__":
    main()

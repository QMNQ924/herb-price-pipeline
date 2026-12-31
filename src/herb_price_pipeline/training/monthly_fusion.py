"""Calendar-safe monthly research, separate from production inference."""
from __future__ import annotations

from datetime import date
import html
import re

import numpy as np
import pandas as pd


def parse_reports(page):
    rows = []
    for block in page.split('class="zixun-item-box"')[1:]:
        published = re.search(r"\d{4}-\d\d-\d\d", block)[0]
        if published < "2020-01-01":
            continue
        link = re.search(r'href="(https://www\.zyctd\.com/jiedu/\d+\.html)"', block)
        title = re.search(r"<span>\s*(\d{4})年(\d+)月综合200", block)
        body = re.sub(r"\s+", "", html.unescape("".join(re.findall(r"<p>\s*([^<]+?)\s*</p>", block))))
        point = re.search(r"(?:(\d{4})年)?(\d+)月(\d+)日[，,]?中药材(?:价格)?综合200指数报收于?([0-9.]+)", body)
        if not all((link, title, point)) or int(title[2]) != int(point[2]) or point[1] not in (None, title[1]):
            raise ValueError(f"unverified monthly report {published}")
        cutoff = date(int(title[1]), int(point[2]), int(point[3])).isoformat()
        if cutoff > published or not float(point[4]) > 0:
            raise ValueError(f"invalid report {published}")
        rows.append(dict(as_of=cutoff, published=published, value=float(point[4]), url=link[1]))
    return rows


def index_change(reports, months):
    # Use the preceding observation month only if both releases are already public.
    r = reports.copy()
    r.index = pd.PeriodIndex(r.as_of, freq="M")
    if r.index.has_duplicates or (r.published < r.as_of).any() or not (r.value > 0).all():
        raise ValueError("invalid industry observations")
    r = r.reindex(months)
    cutoff = pd.Series(months.to_timestamp("M").strftime("%Y-%m-%d"), index=months)
    change = np.log(r.value).diff().shift(1)
    return change.where((r.published.shift(1) <= cutoff) & (r.published.shift(2) <= cutoff))


def source_returns(df):
    # Never average price levels across origins, grades, units or sources.
    d = df.sort_values(["code", "month"]).copy()
    if d.duplicated(["code", "month"]).any() or not (d.price > 0).all():
        raise ValueError("duplicate or invalid monthly quote")
    d["ordinal"] = pd.PeriodIndex(d.month, freq="M").asi8
    d["log"] = np.log(d.price)
    g = d.groupby(["source", "herb", "code"])
    d["change"] = g.log.diff().where(g.ordinal.diff() == 1)
    return d.dropna(subset=["change"]).groupby(["source", "herb", "month"]).change.agg(
        change="median", series_count="size")


def policy_features(events, herb, origin, months):
    cutoff = months.to_timestamp("M")
    out = pd.DataFrame(0, columns=["direct", "context"], index=months)
    for r in events[(events.herb == herb) & (events.origin == origin)].itertuples():
        start = max(pd.Timestamp(d) for d in (r.known_from, r.published_at, r.effective_start))
        end = pd.Timestamp(r.effective_end) if pd.notna(r.effective_end) and r.effective_end else pd.Timestamp.max
        col = {"origin_level": "direct", "context_only": "context"}[r.applicability]
        out.loc[(cutoff >= start) & (cutoff <= end), col] += 1
    return out


def local_features(price):
    x = np.log(price)
    d = x.diff()
    phase = 2 * np.pi * x.index.month / 12
    return pd.DataFrame(dict(ret1=d, ret3=x.diff(3), yoy=x.diff(12),
                             mean3=x - np.log(price.rolling(3).mean()),
                             vol3=d.rolling(3).std(), sin=np.sin(phase), cos=np.cos(phase)))


def train_mask(frame, origin, h):
    return ((frame.group == "core") & (frame.target <= origin)
            & (frame.h == h) & frame.actual.notna())


def metrics(frame):
    a, p, b = (frame[k].to_numpy(float) for k in ("actual", "prediction", "base"))
    if not len(a) or not np.isfinite([a, p, b]).all() or min(a.min(), p.min(), b.min()) <= 0:
        raise ValueError("invalid scores")
    def direction(v):
        return (v > 1e-8).astype(int) - (v < -1e-8).astype(int)
    da = direction(a - b) == direction(p - b)
    denom = ((a - a.mean()) ** 2).sum()
    return dict(n=len(a), mae=np.abs(a-p).mean(), rmse=np.sqrt(np.mean((a-p)**2)),
                mape=100*np.abs((a-p)/a).mean(), da=100*da.mean(),
                r2=1-((a-p)**2).sum()/denom if denom else np.nan,
                up=int((direction(a-b) == 1).sum()), flat=int((direction(a-b) == 0).sum()),
                down=int((direction(a-b) == -1).sum()))


def score_issued(issued, complete, today):
    d = issued.merge(complete[["code", "month", "price"]], how="left",
                     left_on=["code", "target"], right_on=["code", "month"], validate="m:1")
    late = d.issued.str[:7] >= d.target
    pending = d.target >= str(today)[:7]
    d["status"] = np.select([late, pending, d.price.isna()], ["late", "pending", "missing"], "scored")
    d["actual"] = d.price.where(d.status == "scored")
    return d.drop(columns=["price", "month"])


def complete_months(q, before):
    dates = pd.to_datetime(q.date, format="%Y-%m-%d", errors="raise")
    if (dates.isna().any() or q.duplicated(["code", "date"]).any()
            or not (q.price > 0).all() or not np.isfinite(q.price).all()):
        raise ValueError("invalid daily quotes")
    t = q.assign(month=dates.dt.to_period("M"))
    a = t.groupby(["code", "month"]).price.agg(price="mean", days="size").reset_index()
    closed = (a.month < pd.Period(before, "M")) & (a.days == a.month.dt.days_in_month)
    return a.assign(month=a.month.astype(str)).loc[closed].copy()


def pick_peers(prices, core):
    # Held-out targets can use their own historical inputs, never supply training channels.
    r = np.log(prices.loc[:"2024-12"]).diff()
    corr = r.corr(min_periods=24).abs()
    out = {}
    for code in prices:
        scores = corr.loc[code, sorted(set(core)-{code})].dropna()
        if len(scores) >= 2:
            out[code] = scores.nlargest(2).index.tolist()
    return out


def standardize(x, n, masked):
    train = x[:n]
    scale = train.std(axis=(0, 1))
    z = (x - train.mean(axis=(0, 1))) / np.where(scale > 1e-8, scale, 1.)
    z[:, :, masked] = 0.
    return z.clip(-5, 5)


def lstm(x, y, seed, epochs=32):
    import torch
    from torch import nn

    torch.set_num_threads(1)
    torch.manual_seed(seed)
    network = nn.LSTM(x.shape[-1], 12, batch_first=True)
    head = nn.Linear(12, 1)
    opt = torch.optim.Adam([*network.parameters(), *head.parameters()], lr=.01)
    features = torch.tensor(x, dtype=torch.float32)
    target = torch.tensor(y, dtype=torch.float32)
    scale = max(y.std(), 1e-6)
    for _ in range(epochs):
        opt.zero_grad()
        output, _ = network(features[:len(y)])
        loss = nn.functional.smooth_l1_loss(head(output[:, -1]).ravel(), (target-y.mean())/scale)
        loss.backward()
        opt.step()
    with torch.no_grad():
        output, _ = network(features[len(y):])
        pred = head(output[:, -1]).ravel().numpy().astype(float)*scale + y.mean()
    return pred, dict(lstm=network.state_dict(), head=head.state_dict(),
                      y_mean=float(y.mean()), y_scale=float(scale))



def windows(price, features, h):
    if not price.index.equals(features.index) or not np.all(np.diff(price.index.asi8) == 1):
        raise ValueError("non-calendar feature rows")
    for i in range(11, len(price)):
        if price.iloc[i-11:i+1].isna().any():
            continue
        if i+h < len(price) and pd.isna(price.iloc[i+h]):
            continue
        seq = features.iloc[i-5:i+1].to_numpy(float)
        if np.isfinite(seq).all():
            yield i, seq


def check_reference(history, current):
    keys = ["code", "origin", "target", "h"]
    joined = history.merge(current, on=keys, how="outer", validate="1:1")
    if not all(np.allclose(joined[k+"_x"], joined[k+"_y"], rtol=0, atol=1e-7)
               for k in ["base", "actual"]):
        raise ValueError("incompatible frozen prices or prediction keys")



def reference_rows(old):
    return old.loc[old.split == "test",
                   ["series_id", "herb", "origin_month", "target_month", "horizon_months",
                    "origin_price", "actual", "prediction", "model"]].rename(columns={
                        "series_id": "code", "origin_month": "origin", "target_month": "target",
                        "horizon_months": "h", "origin_price": "base"})

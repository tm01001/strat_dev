"""
trend_history.py - Part B of the trending-regime plan (reports/trend_rules_spec.md): do the direction ideas hold over
five years of BTC and ETH, May 2021 to Nov 2026?

No Polymarket prices and no smiles exist for most of this span (Deribit's free trade history starts 21 Nov 2024), so
this tests touch outcomes against a flat-vol price, not a strategy that could have been traded.
Regimes: regime_core rules unchanged, on Deribit perpetual daily bars (08:00 UTC, from May 2019) and DVOL daily closes
(from 24 Mar 2021); the regime of bar D-1 applies to trade day D.
Every day D at 08:00 UTC: Polymarket-style round levels 1%-30% from Binance spot (touchlib.round_levels), running to
23:59:59 ET on the last day of D's month. Price q = zero-drift reflection formula at DVOL of bar D-1 (Step 3's q_flat;
an estimate). Sell at q: P&L per $1 = q - fee(q) - 1{touched}. Settled on Binance spot 1-hour highs/lows from D 08:00
UTC to the window end (an hour's high is the highest 1-minute high, and the window starts and ends on the hour).
Calibration on the Polymarket period: Step 3's touches (data/derived/<COIN>_touches_v2.parquet, round levels, smile
q_lv and flat q_flat) show how far flat pricing moves the with/against split.

Outputs: data/derived/trend_history_touches.parquet, data/derived/<COIN>_regimes_long.parquet,
reports/trend_hist_*.csv. Usage: python3 model/trend_history.py [--tables-only]
"""
import argparse, os, sys
from datetime import date, datetime, timedelta, timezone
import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE); sys.path.insert(0, ROOT)
import regime_core as rc                                                               # noqa: E402
from touchlib import round_levels, month_end_et, t0_utc, to_ms, touch_flat, fee, YEAR, DAY_MS   # noqa: E402
from backtest_v2 import cluster_stats, DERIVED, REPORTS                               # noqa: E402

COINS = ("BTC", "ETH")
TREND = ("Trending up", "Trending down")
LAST_DAY = date(2026, 11, 30)                    # last trade day whose month has settled
POLY_START = "2024-11-21"                        # first day of the smile history and of the Polymarket panel
OUT = os.path.join(DERIVED, "trend_history_touches.parquet")
HOUR_MS = 3600000


def with_trend(regime, side):
    """1.0 where the touch is in the trend's direction (Trending up: reaches; Trending down: dips), 0.0 against it,
    NaN outside the two trending regimes."""
    regime = np.asarray(regime, object); side = np.asarray(side, object)
    return np.where(regime == "Trending up", (side == "Reach").astype(float),
                    np.where(regime == "Trending down", (side == "Dip").astype(float), np.nan))


# ---------------------------------------------------------------- inputs
def regimes_long(coin, end=LAST_DAY):
    """regime_core features on the full Deribit perpetual + DVOL history (bars dated by their 08:00 UTC open)."""
    from data_sources import deribit
    perp = deribit.perp_daily(coin, datetime(2019, 5, 1, tzinfo=timezone.utc), datetime(end.year, end.month, end.day, tzinfo=timezone.utc) + timedelta(days=3))
    perp = perp[perp.ts + DAY_MS <= to_ms(t0_utc(end + timedelta(days=1)))]          # bars that closed by the last trade day
    ts = perp.ts.to_numpy(np.int64)
    gaps = np.where(np.diff(ts) != DAY_MS)[0]
    if len(gaps): perp = perp.iloc[gaps[-1] + 1:]
    dv = deribit.dvol_daily(coin, datetime(2021, 1, 1, tzinfo=timezone.utc), datetime(end.year, end.month, end.day, tzinfo=timezone.utc) + timedelta(days=3))
    implied = {datetime.fromtimestamp(t / 1000, tz=timezone.utc).date(): float(c) for t, c in zip(dv.ts, dv.close)}
    return rc.features(perp.ts.to_numpy(np.int64), perp.high.to_numpy(float), perp.low.to_numpy(float), perp.close.to_numpy(float), implied)


class Hours:
    """Binance 1-hour klines: spot at an hour's open and highs/lows over [t0, t1)."""
    def __init__(self, df):
        df = df.sort_values("ts").drop_duplicates("ts")
        self.ts = df.ts.to_numpy(np.int64); self.o = df.open.to_numpy(float)
        self.h = df.high.to_numpy(float); self.l = df.low.to_numpy(float)

    def open_at(self, t):
        i = np.searchsorted(self.ts, t)
        return float(self.o[i]) if i < len(self.ts) and self.ts[i] == t else None

    def extremes(self, t0, t1):
        a, b = np.searchsorted(self.ts, t0), np.searchsorted(self.ts, t1)      # bars opening in [t0, t1)
        want = int(np.ceil((t1 - t0) / HOUR_MS))
        if b <= a: return None, None, 0.0
        return float(self.h[a:b].max()), float(self.l[a:b].min()), (b - a) / want


def touches(coin, f, hours, start, end=LAST_DAY, min_cov=0.98):
    idx = {d: i for i, d in enumerate(f["dates"])}
    rows, skipped = [], {}
    d = start
    while d <= end:
        d0 = d; d += timedelta(days=1)
        i = idx.get(d0 - timedelta(days=1))
        if i is None or f["REG"][i] is None or not np.isfinite(f["iv"][i]):
            skipped["no regime"] = skipped.get("no regime", 0) + 1; continue
        t0 = to_ms(t0_utc(d0)); t1 = to_ms(month_end_et(d0)) + 1000          # window end 23:59:59 ET, inclusive
        S0 = hours.open_at(t0)
        hmax, lmin, cov = hours.extremes(t0, t1)
        if S0 is None or cov < min_cov:
            skipped["Binance gap"] = skipped.get("Binance gap", 0) + 1; continue
        T = (t1 - t0) / 1000 / YEAR; iv = float(f["iv"][i]) / 100
        for lab, B, up in round_levels(coin, S0):
            q = touch_flat(S0, B, iv, T, up)
            hit = bool(hmax >= B) if up else bool(lmin <= B)
            rows.append(dict(coin=coin, date=d0.isoformat(), month=d0.isoformat()[:7], regime=f["REG"][i], side="Reach" if up else "Dip",
                             B=B, S0=S0, distance_pct=(B / S0 - 1) * 100, T_days=T * 365, iv_flat=iv * 100, q=q, hit=hit,
                             pnl=q - fee(q) - float(hit)))
    return pd.DataFrame(rows), skipped


def build():
    from data_sources import binance
    out = []
    for coin in COINS:
        f = regimes_long(coin)
        reg = pd.DataFrame(dict(date=[x.isoformat() for x in f["dates"]], regime=f["REG"], implied=f["iv"], vrp=f["VRP"],
                                ratio=f["RATIO"], dd30=f["DD30"], ru30=f["RU30"], dvol_pct=f["DPCT"], close=f["cl"]))
        reg.to_parquet(os.path.join(DERIVED, f"{coin}_regimes_long.parquet"), index=False)
        first = next(f["dates"][i] for i in range(f["N"]) if f["REG"][i]) + timedelta(days=1)
        kl, missing = binance.klines(coin, first, LAST_DAY + timedelta(days=2), "1h")
        df, skipped = touches(coin, f, Hours(kl), first)
        print(coin, "first trade day", first, "rows", len(df), "skipped", skipped, "Binance files missing", missing, flush=True)
        out.append(df)
    df = pd.concat(out, ignore_index=True)
    df.to_parquet(OUT, index=False)
    return df


# ---------------------------------------------------------------- tables
SUBSETS = {
    "all": lambda x: np.ones(len(x), bool),
    "with trend": lambda x: (x.with_trend == 1.0).to_numpy(),
    "against trend": lambda x: (x.with_trend == 0.0).to_numpy(),
    "<= 7 days": lambda x: (x.T_days <= 7).to_numpy(),
    "<= 14 days": lambda x: (x.T_days <= 14).to_numpy(),
    "> 14 days": lambda x: (x.T_days > 14).to_numpy(),
    "with trend, <= 14 days": lambda x: ((x.with_trend == 1.0) & (x.T_days <= 14)).to_numpy(),
    "against trend, <= 14 days": lambda x: ((x.with_trend == 0.0) & (x.T_days <= 14)).to_numpy(),
}
PERIODS = {"May 2021-Nov 2026": lambda x: np.ones(len(x), bool),
           "May 2021-Oct 2024 (before smiles)": lambda x: (x.date < POLY_START).to_numpy(),
           "Nov 2024-Nov 2026 (Polymarket period)": lambda x: (x.date >= POLY_START).to_numpy()}
GROUPS = {"Trending up": lambda x: (x.regime == "Trending up").to_numpy(),
          "Trending down": lambda x: (x.regime == "Trending down").to_numpy(),
          "Both trends": lambda x: x.regime.isin(TREND).to_numpy(),
          "All regimes": lambda x: np.ones(len(x), bool)}


def stat(d, pnl="pnl", q="q"):
    st = cluster_stats(d[pnl], d.month) if len(d) else dict(mean=None, se=None, t=None, ess=None, clusters=0)
    bym = d.groupby("month")[pnl].mean() if len(d) else pd.Series(dtype=float)
    pct = lambda v: None if v is None else v * 100
    return dict(trades=len(d), days=d.date.nunique() if len(d) else 0, months=st["clusters"], pnl_c=pct(st["mean"]),
                se_c=pct(st["se"]), t_stat=st["t"], ess=st["ess"], hit_pct=d.hit.mean() * 100 if len(d) else None,
                premium_c=d[q].mean() * 100 if len(d) else None,
                worst_month=bym.idxmin() if len(bym) else None, worst_month_pnl_c=bym.min() * 100 if len(bym) else None)


def split_table(df):
    rows = []
    for coin in COINS + ("BTC+ETH",):
        dc = df if coin == "BTC+ETH" else df[df.coin == coin]
        for per, pf in PERIODS.items():
            dp = dc[pf(dc)]
            for grp, gf in GROUPS.items():
                dg = dp[gf(dp)]
                for sub, sf in SUBSETS.items():
                    if grp == "All regimes" and "trend" in sub: continue
                    rows.append(dict(coin=coin, period=per, regime=grp, subset=sub, **stat(dg[sf(dg)])))
    return pd.DataFrame(rows)


def by_year(df):
    rows = []
    x = df[df.regime.isin(TREND)].copy(); x["year"] = x.date.str[:4]
    for (yr, reg), g in x.groupby(["year", "regime"]):
        for sub in ("all", "with trend", "against trend"):
            rows.append(dict(coin="BTC+ETH", year=yr, regime=reg, subset=sub, **stat(g[SUBSETS[sub](g)])))
    return pd.DataFrame(rows)


def calibration():
    """Polymarket period: Step 3 round-level touches (v2 regimes, Binance 1-minute settlement), smile vs flat price."""
    rows = []
    t = pd.concat([pd.read_parquet(os.path.join(DERIVED, f"{c}_touches_v2.parquet")) for c in COINS])
    t = t[(t.set == "round") & t.regime.isin(TREND) & t.q_flat.notna()].copy()
    t["with_trend"] = with_trend(t.regime, t.side)
    for grp in ("Trending up", "Trending down", "Both trends"):
        g = t if grp == "Both trends" else t[t.regime == grp]
        for sub in ("all", "with trend", "against trend"):
            d = g[SUBSETS[sub](g)]
            for price, pnl, q in (("smile (q_lv)", "pnl_lv", "q_lv"), ("flat DVOL (q_flat)", "pnl_flat", "q_flat")):
                rows.append(dict(coin="BTC+ETH", regime=grp, subset=sub, price=price, **stat(d, pnl, q)))
    return pd.DataFrame(rows)


def premise(split):
    """The plan's Part B conditions (criterion 5), BTC+ETH pooled, May 2021-Nov 2026, both trends, all levels."""
    s = split[(split.coin == "BTC+ETH") & (split.period == "May 2021-Nov 2026") & (split.regime == "Both trends")].set_index("subset")
    p = lambda k: float(s.loc[k, "pnl_c"])
    rows = [dict(rule="A1", condition="against-trend sales at fair: mean P&L > 0", value_c=p("against trend"), holds=p("against trend") > 0),
            dict(rule="B2", condition="with-trend sales earn less than against-trend sales", value_c=p("with trend") - p("against trend"),
                 holds=p("with trend") < p("against trend")),
            dict(rule="C1", condition="with-trend sales at fair: mean P&L < 0", value_c=p("with trend"), holds=p("with trend") < 0),
            dict(rule="E14", condition="sales with <= 14 days earn more than all trending sales", value_c=p("<= 14 days") - p("all"),
                 holds=p("<= 14 days") > p("all")),
            dict(rule="E7", condition="sales with <= 7 days earn more than all trending sales", value_c=p("<= 7 days") - p("all"),
                 holds=p("<= 7 days") > p("all"))]
    out = pd.DataFrame(rows).set_index("rule")
    extra = {"A1c": "A1", "B3": "B2", "C1c": "C1", "D1c": "C1"}
    for r, src in extra.items():
        out.loc[r] = out.loc[src]
    out.loc["D2c"] = dict(condition="A premise and C premise", value_c=np.nan, holds=bool(out.loc["A1", "holds"] and out.loc["C1", "holds"]))
    for r in ("T1", "T1c"):
        out.loc[r] = dict(condition="no condition (Polymarket vs smile; not testable here)", value_c=np.nan, holds=True)
    return out.reset_index()


def write_tables(df):
    df = df.copy(); df["with_trend"] = with_trend(df.regime, df.side)
    T = {"trend_hist_splits": split_table(df), "trend_hist_by_year": by_year(df), "trend_hist_calibration": calibration()}
    T["trend_hist_premise"] = premise(T["trend_hist_splits"])
    os.makedirs(REPORTS, exist_ok=True)
    for name, t in T.items(): t.to_csv(os.path.join(REPORTS, f"{name}.csv"), index=False, float_format="%.4g")
    pd.set_option("display.width", 250)
    s = T["trend_hist_splits"]
    print(s[(s.coin == "BTC+ETH") & (s.regime != "All regimes")].pivot_table(index=["period", "regime"], columns="subset", values="pnl_c", sort=False).round(2).to_string())
    print(T["trend_hist_premise"].to_string())
    print(T["trend_hist_calibration"].pivot_table(index=["regime", "subset"], columns="price", values="pnl_c", sort=False).round(2).to_string())
    return T


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--tables-only", action="store_true", help="rebuild reports/trend_hist_*.csv from the saved touches")
    a = ap.parse_args()
    df = pd.read_parquet(OUT) if a.tables_only and os.path.exists(OUT) else build()
    write_tables(df)

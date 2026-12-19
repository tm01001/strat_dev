"""
backtest_v2.py - regime backtest v2 (Step 3): sell Polymarket-style monthly one-touches, priced on the day's smile.

Regimes: regime_core.features with the BTC rules unchanged for every coin. Inputs: Deribit perpetual daily bars
(08:00 UTC; gaps filled from Binance 08:00-UTC bars, counted) and implied vol = DVOL (BTC, ETH) or, for SOL, the
30-day ATM vol from the Step 1 smiles. The regime used on trade day D is that of bar D-1, which closes at D 08:00 UTC,
so nothing after the trade time enters the classification.
Trades: every day D at 08:00 UTC, sell one-touches running to 23:59:59 ET on the last day of D's month:
  (a) +/-10% and +/-15% of Binance spot; (b) round levels (touchlib.round_levels) between 1% and 30% away.
Prices: q_lv  = lv_touch Crank-Nicolson PDE on day D's smile interpolated to the remaining time;
        q_flat = reflection formula at the regime's implied vol (DVOL / SOL ATM30, as v1 did);
        q_atm  = reflection formula at the smile's ATM vol for the same maturity (isolates skew/wings).
Settlement: Binance spot 1-minute highs/lows from D 08:00 UTC to the window end. P&L per $1 payout, selling at q:
  q - 0.01 q (1 - q) - 1{touched}.
Output: data/derived/<COIN>_touches_v2.parquet and CSV summaries in reports/.

Usage: python3 model/backtest_v2.py [BTC ETH SOL] [--start YYYY-MM-DD] [--end YYYY-MM-DD] [--workers 4]
"""
import argparse, json, math, os, sys, time
from datetime import date, datetime, timedelta, timezone
import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE); sys.path.insert(0, ROOT)
import regime_core as rc                                                  # noqa: E402
import smiles as sm                                                       # noqa: E402
from touchlib import (Minutes, PCT_LEVELS, round_levels, month_end_et, t0_utc, to_ms, touch_lv, touch_flat, fee,   # noqa: E402
                      dist_bucket, dte_bucket, build_bars, DAY_MS, YEAR)

DERIVED = os.path.join(ROOT, "data", "derived"); REPORTS = os.path.join(ROOT, "reports")
REG_ORDER = rc.ORDER


# ---------------------------------------------------------------- inputs
def load_minutes(coin, start, end):
    from data_sources import binance
    df, missing = binance.klines(coin, start, end)
    return (Minutes(df) if df is not None else None), missing


def regime_features(coin, smiles_df, minutes, start, end):
    """Regime features over [start - warm-up, end]. Returns (features, info)."""
    from data_sources import deribit
    warm = start - timedelta(days=420)
    perp = deribit.perp_daily(coin, datetime(warm.year, warm.month, warm.day, tzinfo=timezone.utc),
                              datetime(end.year, end.month, end.day, tzinfo=timezone.utc) + timedelta(days=2))
    bars, filled = build_bars(perp, minutes, warm, end)
    now = time.time() * 1000
    bars = bars[bars.ts + DAY_MS <= now]                                  # drop the partial bar
    if coin in ("BTC", "ETH"):
        dv = deribit.dvol_daily(coin, datetime(warm.year, warm.month, warm.day, tzinfo=timezone.utc),
                                datetime(end.year, end.month, end.day, tzinfo=timezone.utc) + timedelta(days=2))
        implied = {datetime.fromtimestamp(t / 1000, tz=timezone.utc).date(): float(c) for t, c in zip(dv.ts, dv.close)}
        iname = f"Deribit {coin} DVOL (1D close)"
    else:
        day = smiles_df.groupby("date").atm30_iv.first().dropna()
        implied = {date.fromisoformat(d): float(v) for d, v in day.items()}
        iname = "SOL 30-day ATM vol from Deribit SOL_USDC smiles (Step 1)"
    f = rc.features(bars.ts.to_numpy(np.int64), bars.high.to_numpy(float), bars.low.to_numpy(float), bars.close.to_numpy(float), implied)
    info = dict(bars_first=str(f["dates"][0]), bars_last=str(f["dates"][-1]), bars_filled_from_binance=int(filled), implied=iname,
                n_bars=int(f["N"]), first_regime=str(next((f["dates"][i] for i in range(f["N"]) if f["REG"][i]), None)))
    return f, info


# ---------------------------------------------------------------- trade specs (parent) and pricing (workers)
def trade_specs(coin, smiles_df, minutes, f, start, end, min_cov=0.98):
    idx = {d: i for i, d in enumerate(f["dates"])}
    by_date = {d: g.to_dict("records") for d, g in smiles_df[smiles_df.fit != "none"].groupby("date")}
    specs, skipped = [], {}
    def skip(why): skipped[why] = skipped.get(why, 0) + 1
    d = start
    while d <= end:
        ds = d.isoformat(); d0 = d; d += timedelta(days=1)
        rows = by_date.get(ds)
        if not rows: skip("no smile"); continue
        if rows[0]["day_quality"] == "unusable" or not any(r["fit"] == "full" for r in rows): skip("smile unusable"); continue
        i = idx.get(d0 - timedelta(days=1))
        if i is None or f["REG"][i] is None: skip("no regime"); continue
        t0 = to_ms(t0_utc(d0)); t1 = to_ms(month_end_et(d0))
        if minutes is None or minutes.last_ts() < t1 - 60000: skip("settlement window not complete"); continue
        S0 = minutes.price_at(t0)
        hmax, lmin, cov = minutes.extremes(t0, t1)
        if S0 is None or cov < min_cov: skip("Binance gap"); continue
        T = (t1 - t0) / 1000 / YEAR
        levels = [("pct", lab, S0 * m, up) for lab, m, up in PCT_LEVELS] + [("round", lab, B, up) for lab, B, up in round_levels(coin, S0)]
        lv = [dict(set=s, label=lab, B=B, up=up, hit=bool(hmax >= B) if up else bool(lmin <= B)) for s, lab, B, up in levels]
        specs.append(dict(coin=coin, date=ds, month=ds[:7], S0=S0, T=T, regime=f["REG"][i], iv_flat=float(f["iv"][i]) / 100,
                          vrp=float(f["VRP"][i]), smile=rows, levels=lv, window=rows[0]["window"], quality=rows[0]["day_quality"]))
        # carry-over info for the report
    return specs, skipped


def price_spec(spec):
    s = sm.Surface(spec["smile"]); T = spec["T"]; S0 = spec["S0"]
    p_T, how, refit = s.slice_params(T)
    atmT, _ = s.atm_vol(T)
    out = []
    for L in spec["levels"]:
        q = touch_lv(p_T, T, S0, L["B"], L["up"])
        qf = touch_flat(S0, L["B"], spec["iv_flat"], T, L["up"])
        qa = touch_flat(S0, L["B"], atmT, T, L["up"])
        hit = float(L["hit"]); dist = (L["B"] / S0 - 1) * 100
        out.append(dict(coin=spec["coin"], date=spec["date"], month=spec["month"], regime=spec["regime"], set=L["set"], label=L["label"],
                        side="Reach" if L["up"] else "Dip", B=L["B"], S0=S0, distance_pct=dist, dist_bucket=dist_bucket(dist),
                        T_days=T * 365, dte_bucket=dte_bucket(T * 365), q_lv=q, q_flat=qf, q_atm=qa, iv_flat=spec["iv_flat"] * 100,
                        atm_T=atmT * 100, hit=bool(L["hit"]), pnl_lv=q - fee(q) - hit,
                        pnl_flat=None if qf is None else qf - fee(qf) - hit, pnl_atm=qa - fee(qa) - hit,
                        slice_how=how, slice_refit_pts=refit, window=spec["window"], quality=spec["quality"]))
    return out


def run_coin(coin, start, end, workers=4):
    from multiprocessing import Pool
    smiles_df = sm.load(coin)
    s_first = date.fromisoformat(smiles_df.date.min()); start = max(start, s_first)
    minutes, missing = load_minutes(coin, start - timedelta(days=420), end + timedelta(days=40))
    f, info = regime_features(coin, smiles_df, minutes, start, end)
    specs, skipped = trade_specs(coin, smiles_df, minutes, f, start, end)
    print(coin, "trade days", len(specs), "skipped", skipped, info, flush=True)
    rows = []
    with Pool(workers) as pool:
        for i, r in enumerate(pool.imap(price_spec, specs, chunksize=4)):
            rows += r
            if i % 100 == 0: print(coin, "priced", i, "/", len(specs), flush=True)
    df = pd.DataFrame(rows)
    os.makedirs(DERIVED, exist_ok=True)
    df.to_parquet(os.path.join(DERIVED, f"{coin}_touches_v2.parquet"), index=False)
    # regime daily series for the report
    reg = pd.DataFrame(dict(date=[d.isoformat() for d in f["dates"]], regime=f["REG"], implied=f["iv"], vrp=f["VRP"], ratio=f["RATIO"],
                            dd30=f["DD30"], ru30=f["RU30"], dvol_pct=f["DPCT"], close=f["cl"]))
    reg.to_parquet(os.path.join(DERIVED, f"{coin}_regimes_v2.parquet"), index=False)
    json.dump(dict(info=info, skipped=skipped, binance_missing_days=missing, n_trade_days=len(specs)),
              open(os.path.join(DERIVED, f"{coin}_backtest_v2_meta.json"), "w"), indent=1)
    return df


# ---------------------------------------------------------------- summaries
MIN_CLUSTERS = 5          # fewer settlement months / windows than this: no standard error, t-stat or ESS (meaningless)


def cluster_stats(x, clusters):
    """Mean, cluster-robust (by settlement month) standard error, effective sample size, t-stat.
    With fewer than MIN_CLUSTERS clusters only the mean is returned: clustered errors need many clusters."""
    x = np.asarray(x, float); c = np.asarray(clusters); N = len(x)
    C = len(pd.unique(c)) if N else 0
    if N < 2 or C < MIN_CLUSTERS: return dict(n=N, mean=float(x.mean()) if N else None, se=None, ess=None, t=None, clusters=C)
    m = x.mean(); s2 = x.var(ddof=1)
    sums = pd.Series(x - m).groupby(c).sum().to_numpy()
    v_cl = (sums ** 2).sum() / N ** 2 * (C / (C - 1) if C > 1 else 1.0)
    v_naive = s2 / N
    ess = min(N, N * v_naive / v_cl) if v_cl > 0 else None
    return dict(n=N, mean=m, se=math.sqrt(v_cl) if v_cl > 0 else None, ess=ess, t=m / math.sqrt(v_cl) if v_cl > 0 else None, clusters=C)


def group_summary(df, keys, pnl="pnl_lv"):
    out = []
    for g, d in df.groupby(keys, sort=False, observed=True):
        g = g if isinstance(g, tuple) else (g,)
        st = cluster_stats(d[pnl], d["month"])
        bym = d.groupby("month")[pnl].agg(["mean", "size"])
        bym = bym[bym["size"] >= 5] if (bym["size"] >= 5).any() else bym
        wm = bym["mean"].idxmin()
        out.append(dict(**dict(zip(keys, g)), trades=len(d), days=d.date.nunique(), months=st["clusters"],
                        pnl_c=st["mean"] * 100, se_c=None if st["se"] is None else st["se"] * 100, t_stat=st["t"],
                        ess=st["ess"], hit_pct=d.hit.mean() * 100, premium_c=d.q_lv.mean() * 100,
                        worst_month=wm, worst_month_pnl_c=bym.loc[wm, "mean"] * 100,
                        pnl_flat_c=d.pnl_flat.mean() * 100 if d.pnl_flat.notna().any() else None,
                        pnl_atm_c=d.pnl_atm.mean() * 100,
                        lv_minus_flat_c=(d.q_lv - d.q_flat).mean() * 100 if d.q_flat.notna().any() else None,
                        lv_minus_atm_c=(d.q_lv - d.q_atm).mean() * 100))
    return pd.DataFrame(out)


def order_regimes(df, col="regime"):
    cats = [r for r in REG_ORDER + ["All"] if r in set(df[col])]
    df[col] = pd.Categorical(df[col], cats, ordered=True)
    return df.sort_values([c for c in df.columns if c in ("coin", "set", col)])


def summaries(df):
    """All Step 3 tables. df: concatenated touches for all coins."""
    df = df.copy()
    alld = df.copy(); alld["regime"] = "All"
    both = pd.concat([df, alld])
    T = {}
    T["by_regime"] = order_regimes(group_summary(both, ["coin", "set", "regime"]))
    T["by_regime_good_only"] = order_regimes(group_summary(both[both.quality == "good"], ["coin", "set", "regime"]))
    T["by_level_pct"] = group_summary(df[df.set == "pct"], ["coin", "label"])
    rd = df[df.set == "round"].copy()
    rd["dist_bucket"] = pd.Categorical(rd.dist_bucket, ["0-5%", "5-10%", "10-15%", "15-20%", "20-30%", ">30%"], ordered=True)
    T["by_distance_round"] = group_summary(rd.sort_values("dist_bucket"), ["coin", "side", "dist_bucket"])
    dd = df.copy(); dd["dte_bucket"] = pd.Categorical(dd.dte_bucket, ["0-3d", "3-7d", "7-14d", "14-21d", "21-31d"], ordered=True)
    T["by_dte"] = group_summary(dd.sort_values("dte_bucket"), ["coin", "set", "dte_bucket"])
    T["by_regime_side"] = order_regimes(group_summary(both, ["coin", "regime", "side"]))
    return T


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("coins", nargs="*", default=["BTC", "ETH", "SOL"])
    ap.add_argument("--start", default="2021-01-01"); ap.add_argument("--end", default=None)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--tables-only", action="store_true", help="rebuild reports/v2_*.csv from the saved touches, no pricing")
    a = ap.parse_args()
    end = date.fromisoformat(a.end) if a.end else datetime.now(timezone.utc).date() - timedelta(days=1)
    if not a.tables_only:
        for c in a.coins:
            run_coin(c.upper(), date.fromisoformat(a.start), end, a.workers)
    df = pd.concat([pd.read_parquet(os.path.join(DERIVED, f"{c}_touches_v2.parquet")) for c in ("BTC", "ETH", "SOL")
                    if os.path.exists(os.path.join(DERIVED, f"{c}_touches_v2.parquet"))])
    os.makedirs(REPORTS, exist_ok=True)
    for name, t in summaries(df).items():
        t.to_csv(os.path.join(REPORTS, f"v2_{name}.csv"), index=False, float_format="%.4g")
    print(pd.read_csv(os.path.join(REPORTS, "v2_by_regime.csv")).to_string())

"""
viewfree_bt.py - selling rules that use no vol forecast, on the Step 4 Polymarket panel, with a $10,000 equity curve.

The plan (rules, statistics, decision rule, sizing) was fixed before running: reports/view_free_rules_spec.md.
Results: reports/view_free_rules.md, CSVs reports/vf_*.csv, charts reports/fig_vf_*.png.

Inputs: data/derived/pm_panel.parquet (Step 4: YES price at 12:00 UTC as the mid, Binance spot, smile fair q_lv,
regime of bar D-1, resolution), data/smiles/<COIN>.parquet (the day's smile), data/derived/deribit_spreads.json
(Deribit's quoted relative half-spread h per coin; model/deribit_spreads.py), config/monitor.json (wick allowances).
Added per panel row (same PDE and slice as q_lv): q_ask = touch value on the ask smile (mid smile vols x (1 + h);
estimate, one day's spread applied to the whole history), q_hi = max(q_lv, q_ask), delta per 1% move (mid PDE) and the
live wick allowance |delta| x wick %. Saved to data/derived/pm_panel_band.parquet.

Fills as in Step 4: bid = mid - 1c (primary) or mid - 0.5c, fee 0.01 bid (1 - bid), net = bid - fee,
P&L per $1 payout = net - 1{resolved YES}. Rules: RULES below; each in all regimes and in Stressed only.

Usage: python3 model/viewfree_bt.py [--workers 4] [--tables-only]
"""
import argparse, json, math, os, sys
from datetime import date, datetime, timedelta
import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE); sys.path.insert(0, ROOT)
import smiles as sm                                                                    # noqa: E402
import deribit_spreads                                                                 # noqa: E402
from touchlib import touch_pde, value_at, pde_steps, PDE_NX, t0_utc, fee, YEAR        # noqa: E402
from backtest_v2 import cluster_stats, DERIVED, REPORTS, REG_ORDER                    # noqa: E402
from polymarket_bt import OBS_HOUR, trades as pm_trades                               # noqa: E402

BAND = os.path.join(DERIVED, "pm_panel_band.parquet")
WICK_PCT = json.load(open(os.path.join(ROOT, "config", "monitor.json")))["wick_pct"]

# Rule id -> (short label, mask function on a trades frame with columns net, edge, q_lv, q_hi, wick)
RULES = {
    "R0": ("Sell everything (reference)", lambda x: np.ones(len(x), bool)),
    "R1": ("Market hurdle: net > fair", lambda x: (x.edge > 0).to_numpy()),
    "R2": ("Ask-smile hurdle: net > fair on Deribit ask vols", lambda x: (x.net > x.q_hi).to_numpy()),
    "R3a": ("Edge >= 0.25c", lambda x: (x.edge >= 0.0025 - 1e-12).to_numpy()),
    "R3b": ("Edge >= 0.5c", lambda x: (x.edge >= 0.005 - 1e-12).to_numpy()),
    "R3c": ("Edge >= 1c", lambda x: (x.edge >= 0.01 - 1e-12).to_numpy()),
    "R3d": ("Edge >= 2c", lambda x: (x.edge >= 0.02 - 1e-12).to_numpy()),
    "R4a": ("Edge >= 10% of fair", lambda x: (x.edge >= 0.10 * x.q_lv).to_numpy()),
    "R4b": ("Edge >= 25% of fair", lambda x: (x.edge >= 0.25 * x.q_lv).to_numpy()),
    "R4c": ("Edge >= 50% of fair", lambda x: (x.edge >= 0.50 * x.q_lv).to_numpy()),
    "R5": ("Market hurdle net of wick allowance", lambda x: ((x.edge - x.wick) > 0).to_numpy()),
}
FILTERS = {"all": "All regimes", "stressed": "Stressed only"}
STAKE_PCT, START_CASH = 0.01, 10000.0
COINS = ("BTC", "ETH", "SOL")


# ---------------------------------------------------------------- pricing: ask smile, delta
def scaled_slice(p, h):
    """SVI slice with every vol scaled by (1 + h): total variance x (1 + h)^2 (a and b scale, shape kept)."""
    q = np.array(p, float).copy(); lam = (1.0 + h) ** 2
    q[0] *= lam; q[1] *= lam
    return q


def touch_value_delta(p_T, T, S0, B, up):
    """touchlib.touch_lv plus the delta per 1% spot move (value at +1% minus value at -1%, halved), per $1."""
    b = math.log(B / S0)
    if (up and b <= 0) or ((not up) and b >= 0): return 1.0, 0.0
    if abs(b) > 1.2: return 0.0, 0.0
    x, V, _ = touch_pde(b, up, p_T, T, T, nx=PDE_NX, steps_per_day=pde_steps(T))
    u = math.log(1.01)
    return min(max(value_at(x, V, 0.0), 0.0), 1.0), (value_at(x, V, u) - value_at(x, V, -u)) / 2


def band_spec(spec):
    s = sm.Surface(spec["smile"]); T = spec["T"]
    p_T, how, _ = s.slice_params(T)
    p_ask = scaled_slice(p_T, spec["h"])
    out = []
    for key, B, up in spec["levels"]:
        q, d = touch_value_delta(p_T, T, spec["S0"], B, up)
        qa, _ = touch_value_delta(p_ask, T, spec["S0"], B, up)
        out.append(dict(key=key, q_mid=q, q_ask=qa, delta_1pct=d))
    return out


def add_band(panel, h, workers=4):
    """q_ask, q_hi, delta_1pct and wick for every panel row that has a smile fair value (same days and slices as q_lv)."""
    from multiprocessing import Pool
    specs = []
    for coin, g in panel[panel.q_lv.notna()].groupby("coin"):
        sdf = sm.load(coin)
        by_date = {d: x.to_dict("records") for d, x in sdf[sdf.fit != "none"].groupby("date")}
        for (d, we, S0), x in g.groupby(["date", "window_end", "S0"]):
            T = (datetime.fromisoformat(we) - t0_utc(date.fromisoformat(d), OBS_HOUR)).total_seconds() / YEAR
            specs.append(dict(smile=by_date[d], T=T, S0=S0, h=h[coin],
                              levels=[(i, B, sd == "Reach") for i, B, sd in zip(x.index, x.B, x.side)]))
    res = {}
    with Pool(workers) as pool:
        for n, rows in enumerate(pool.imap(band_spec, specs, chunksize=4), 1):
            for r in rows: res[r["key"]] = r
            if n % 250 == 0: print("band", n, "/", len(specs), flush=True)
    out = panel.copy()
    for col in ("q_mid", "q_ask", "delta_1pct"):
        out[col] = [res[i][col] if i in res else np.nan for i in out.index]
    out["q_hi"] = np.fmax(out.q_lv, out.q_ask)
    out["wick"] = out.delta_1pct.abs() * out.coin.map(WICK_PCT)
    return out


# ---------------------------------------------------------------- rules
def signal_frame(band):
    """Step 4 trades (both half-spreads, completed events, rows with a fair value) with net, edge and every rule's flag."""
    tr = pm_trades(band)
    tr = tr[tr.q_lv.notna()].copy()
    tr["net"] = tr.sell_px - fee(tr.sell_px)
    tr["edge"] = tr.net - tr.q_lv
    for rid, (_, fn) in RULES.items(): tr[rid] = fn(tr)
    tr["pool_cluster"] = tr.window_end                     # BTC, ETH, SOL events of one month share a path
    tr["half"] = np.where(tr.window_end < "2025-12-01T12", "Dec 2024-Nov 2025", "Dec 2025-Nov 2026")
    return tr


def variants():
    return [(rid, f) for rid in RULES for f in FILTERS]


def select(tr, rid, f):
    m = tr[rid].to_numpy()
    if f == "stressed": m = m & (tr.regime == "Stressed").to_numpy()
    return tr[m]


def stats_row(d, cluster_col, base_n=None):
    st = cluster_stats(d.pnl, d[cluster_col]) if len(d) else dict(mean=None, se=None, t=None, ess=None, clusters=0)
    pe = d.groupby(cluster_col).pnl.mean() if len(d) else pd.Series(dtype=float)
    return dict(trades=len(d), share_pct=None if not base_n else len(d) / base_n * 100, markets=d.market_id.nunique(),
                clusters=st["clusters"], pnl_c=None if st["mean"] is None else st["mean"] * 100,
                se_c=None if st["se"] is None else st["se"] * 100, t_stat=st["t"], ess=st["ess"],
                hit_pct=d.resolution.mean() * 100 if len(d) else None, edge_c=d.edge.mean() * 100 if len(d) else None,
                mid_c=d.p_mid.mean() * 100 if len(d) else None,
                worst_cluster=pe.idxmin() if len(pe) else None, worst_cluster_pnl_c=pe.min() * 100 if len(pe) else None)


def by_rule(tr, extra_keys=()):
    """One row per coin (and all coins pooled) x kind x half-spread x rule x regime filter [x extra keys]."""
    rows = []
    for (kind, hs), g in tr.groupby(["kind", "half_spread_c"]):
        for coin in COINS + ("All coins",):
            gc = g if coin == "All coins" else g[g.coin == coin]
            if gc.empty: continue
            cl = "pool_cluster" if coin == "All coins" else "event"
            for ek, ge in (gc.groupby(list(extra_keys)) if extra_keys else [((), gc)]):
                ek = ek if isinstance(ek, tuple) else (ek,)
                base = len(ge)
                for rid, f in variants():
                    d = select(ge, rid, f)
                    rows.append(dict(coin=coin, kind=kind, half_spread_c=hs, **dict(zip(extra_keys, ek)), rule=rid,
                                     regime_filter=f, label=RULES[rid][0], **stats_row(d, cl, base)))
    return pd.DataFrame(rows)


def by_regime(tr):
    """All-regime rules split by the regime of the trade day (where each rule's P&L comes from)."""
    rows = []
    t2 = tr.copy(); t2["regime"] = t2.regime.fillna("No regime")
    for (kind, hs, coin, reg), g in t2.groupby(["kind", "half_spread_c", "coin", "regime"]):
        for rid in RULES:
            d = g[g[rid]]
            rows.append(dict(coin=coin, kind=kind, half_spread_c=hs, regime=reg, rule=rid, label=RULES[rid][0], **stats_row(d, "event", len(g))))
    out = pd.DataFrame(rows)
    out["regime"] = pd.Categorical(out.regime, [r for r in REG_ORDER + ["No regime"] if r in set(out.regime)], ordered=True)
    return out.sort_values(["kind", "half_spread_c", "coin", "regime", "rule"])


def decision(tab, halves):
    """The plan's decision rule, on monthly ladders at bid = mid - 1c. Baseline: R1, all regimes."""
    t = tab[(tab.kind == "monthly") & (tab.half_spread_c == 1.0)].set_index(["coin", "rule", "regime_filter"])
    hv = halves[(halves.kind == "monthly") & (halves.half_spread_c == 1.0) & (halves.coin == "All coins")].set_index(["rule", "regime_filter", "half"])
    rows = []
    for rid, f in variants():
        if (rid, f) == ("R1", "all") or rid == "R0": continue
        better = [c for c in COINS if (t.loc[(c, rid, f), "pnl_c"] or -1e9) > t.loc[(c, "R1", "all"), "pnl_c"]]
        halves_ok = all((hv.loc[(rid, f, h), "pnl_c"] or -1e9) > hv.loc[("R1", "all", h), "pnl_c"] for h in hv.index.levels[2])
        min_tr = int(min(t.loc[(c, rid, f), "trades"] for c in COINS))
        rows.append(dict(rule=rid, regime_filter=f, label=RULES[rid][0], coins_better=len(better), better_in=" ".join(better),
                         both_halves_better=halves_ok, min_trades_per_coin=min_tr,
                         qualifies=len(better) >= 2 and halves_ok and min_tr >= 150,
                         pooled_pnl_c=t.loc[("All coins", rid, f), "pnl_c"], pooled_t=t.loc[("All coins", rid, f), "t_stat"]))
    r1 = t.loc[("All coins", "R1", "all")]
    rows.insert(0, dict(rule="R1", regime_filter="all", label=RULES["R1"][0], coins_better=None, better_in="baseline",
                        both_halves_better=None, min_trades_per_coin=int(min(t.loc[(c, "R1", "all"), "trades"] for c in COINS)),
                        qualifies=None, pooled_pnl_c=r1.pnl_c, pooled_t=r1.t_stat))
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- $10,000 equity curve
def settle_days(panel_coin):
    """market_id -> (settlement date, payoff per NO share). Untouched: window-end date, 1. Touched: the day after the
    market's last untouched panel row (estimate), 0."""
    out = {}
    for mid, g in panel_coin.groupby("market_id"):
        res = float(g.resolution.iloc[0])
        if res >= 0.5:
            out[mid] = (date.fromisoformat(g.date.max()) + timedelta(days=1), 0.0)
        else:
            out[mid] = (datetime.fromisoformat(g.window_end.iloc[0]).date(), 1.0)
    return out


def simulate(entries, marks, settle, calendar, start_cash=START_CASH, stake_pct=STAKE_PCT):
    """Daily account: settle, mark, then enter. entries: {date: [(market_id, cost per $1 payout)]};
    marks: {(market_id, date): YES mid}; settle: {market_id: (date, payoff)}. Returns a DataFrame by day."""
    cash, pos, last_mark, rows = start_cash, {}, {}, []
    by_settle = {}
    for m, (d, _) in settle.items(): by_settle.setdefault(d, []).append(m)
    for d in calendar:
        for m in by_settle.get(d, []):
            if m in pos: cash += pos.pop(m) * settle[m][1]
        open_val = 0.0
        for m, sh in pos.items():
            p = marks.get((m, d))
            if p is not None: last_mark[m] = p
            open_val += sh * (1.0 - last_mark.get(m, 0.0))
        value = cash + open_val
        todays = entries.get(d, [])
        capped = False; spent = 0.0
        if todays:
            stake = stake_pct * value
            scale = 1.0 if stake * len(todays) <= cash else max(cash, 0.0) / (stake * len(todays))
            capped = scale < 1.0
            for m, cost in todays:
                amt = stake * scale
                pos[m] = pos.get(m, 0.0) + amt / cost
                last_mark.setdefault(m, marks.get((m, d), 0.0))
                spent += amt
            cash -= spent
            open_val = sum(sh * (1.0 - last_mark.get(m, 0.0)) for m, sh in pos.items())
        rows.append(dict(date=d, cash=cash, open_value=open_val, value=cash + open_val, entries=len(todays), capped=capped))
    return pd.DataFrame(rows)


def equity_curves(tr, band):
    """Monthly ladders, bid = mid - 1c. Per coin a $10,000 account per variant; 'All coins' = three $3,333.33 accounts."""
    done = band[(band.kind == "monthly") & band.resolution.notna() & band.binance_hit_after.notna()]
    t = tr[(tr.kind == "monthly") & (tr.half_spread_c == 1.0)]
    d0 = date.fromisoformat(t.date.min())                 # first day with a smile fair value (21 Nov 2024)
    d1 = max(datetime.fromisoformat(w).date() for w in done.window_end.unique()) + timedelta(days=1)
    calendar = [d0 + timedelta(days=i) for i in range((d1 - d0).days + 1)]
    curves = []
    for coin in COINS:
        pc = done[done.coin == coin]
        marks = {(m, date.fromisoformat(d)): p for m, d, p in zip(pc.market_id, pc.date, pc.p_mid)}
        settle = settle_days(pc)
        tc = t[t.coin == coin]
        for rid, f in variants():
            s = select(tc, rid, f)
            entries = {}
            for m, d, px in zip(s.market_id, s.date, s.sell_px):
                entries.setdefault(date.fromisoformat(d), []).append((m, 1.0 - px + fee(px)))
            for acct, cash0 in ((coin, START_CASH), ("All coins", START_CASH / 3)):
                c = simulate(entries, marks, settle, calendar, start_cash=cash0)
                c["coin"], c["account"], c["rule"], c["regime_filter"] = coin, acct, rid, f
                curves.append(c)
    cv = pd.concat(curves, ignore_index=True)
    per_coin = cv[cv.account != "All coins"].drop(columns="account")
    combo = (cv[cv.account == "All coins"].groupby(["rule", "regime_filter", "date"], sort=False)
             .agg(cash=("cash", "sum"), open_value=("open_value", "sum"), value=("value", "sum"), entries=("entries", "sum"),
                  capped=("capped", "sum")).reset_index())
    combo["coin"] = "All coins"
    return pd.concat([per_coin, combo], ignore_index=True)


def equity_summary(cv):
    rows = []
    for (coin, rid, f), g in cv.groupby(["coin", "rule", "regime_filter"], sort=False):
        g = g.sort_values("date"); v = g.value.to_numpy()
        peak = np.maximum.accumulate(v); dd = (v / peak - 1).min() * 100
        me = g.set_index(pd.to_datetime(g.date)).value.resample("ME").last()
        mret = me.pct_change(); mret.iloc[0] = me.iloc[0] / v[0] - 1 if len(me) else np.nan
        start = START_CASH
        dr = np.diff(v) / v[:-1]                                   # daily returns on a calendar-day grid (markets trade daily)
        years = (len(v) - 1) / 365.0
        vol = dr.std(ddof=1) * math.sqrt(365) if len(dr) > 1 else np.nan
        rows.append(dict(coin=coin, rule=rid, regime_filter=f, label=RULES[rid][0], start_usd=start, final_usd=v[-1],
                         return_pct=(v[-1] / start - 1) * 100, years=years,
                         ann_return_pct=((v[-1] / start) ** (1 / years) - 1) * 100 if years > 0 and v[-1] > 0 else np.nan,
                         ann_vol_pct=vol * 100, sharpe=dr.mean() * 365 / vol if vol and vol > 0 else np.nan,
                         sharpe_monthly=mret.mean() * 12 / (mret.std() * math.sqrt(12)) if mret.std() > 0 else np.nan,
                         max_drawdown_pct=dd,
                         return_to_drawdown=(v[-1] / start - 1) * 100 / -dd if dd < 0 else None,
                         worst_month=mret.idxmin().strftime("%Y-%m") if mret.notna().any() else None,
                         worst_month_pct=mret.min() * 100 if mret.notna().any() else None,
                         peak_deployed_pct=(g.open_value / g.value).max() * 100,
                         mean_deployed_pct=(g.open_value / g.value).mean() * 100,
                         entries=int(g.entries.sum()), days_capped=int((g.capped > 0).sum())))
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- run
def good_days():
    out = []
    for coin in COINS:
        s = sm.load(coin).groupby("date").day_quality.first()
        out.append(pd.DataFrame(dict(coin=coin, date=s.index, day_quality=s.to_numpy())))
    return pd.concat(out)


def event_direction(band):
    """event -> 'up month' / 'down month': Binance spot at the event's last panel day vs its first (12:00 UTC; derived)."""
    b = band.sort_values("date")
    r = b.groupby("event").S0.agg(["first", "last"])
    return pd.Series(np.where(r["last"] > r["first"], "up month", "down month"), index=r.index, name="month_dir")


def write_tables(band):
    tr = signal_frame(band)
    tr = tr.merge(good_days(), on=["coin", "date"], how="left")
    tr = tr.merge(event_direction(band), left_on="event", right_index=True, how="left")
    mo = tr[tr.kind == "monthly"]
    T = {"vf_by_rule": by_rule(tr), "vf_by_regime": by_regime(tr), "vf_halves": by_rule(tr, ("half",)),
         "vf_good_only": by_rule(tr[tr.day_quality == "good"]),
         "vf_by_side": by_rule(mo, ("side",)),
         "vf_by_direction": by_rule(mo, ("month_dir",))}          # diagnostic added after the plan: drift dependence
    T["vf_decision"] = decision(T["vf_by_rule"], T["vf_halves"])
    cv = equity_curves(tr, band)
    T["vf_equity_summary"] = equity_summary(cv)
    os.makedirs(REPORTS, exist_ok=True)
    for name, t in T.items(): t.to_csv(os.path.join(REPORTS, f"{name}.csv"), index=False, float_format="%.4g")
    cv.to_csv(os.path.join(REPORTS, "vf_equity_daily.csv.gz"), index=False, float_format="%.2f")
    pd.set_option("display.width", 250)
    print(T["vf_decision"].to_string())
    m = T["vf_by_rule"]; m = m[(m.kind == "monthly") & (m.half_spread_c == 1.0)]
    print(m.pivot_table(index=["rule", "regime_filter"], columns="coin", values="pnl_c", sort=False).round(2).to_string())
    e = T["vf_equity_summary"]
    print(e.pivot_table(index=["rule", "regime_filter"], columns="coin", values="final_usd", sort=False).round(0).to_string())
    return T, cv


def main(workers=4, tables_only=False):
    if tables_only and os.path.exists(BAND):
        band = pd.read_parquet(BAND)
    else:
        panel = pd.read_parquet(os.path.join(DERIVED, "pm_panel.parquet"))
        band = add_band(panel, deribit_spreads.load(), workers)
        chk = (band.q_mid - band.q_lv).abs()
        print("q_mid vs stored q_lv: max abs diff", float(chk.max()), flush=True)
        band.to_parquet(BAND, index=False)
    return write_tables(band)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--tables-only", action="store_true", help="rebuild reports/vf_*.csv from the saved band panel")
    a = ap.parse_args()
    main(a.workers, a.tables_only)

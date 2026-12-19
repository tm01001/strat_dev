"""
trend_bt.py - Part A of the trending-regime plan (reports/trend_rules_spec.md): rules for Trending up / Trending down
days on the Polymarket monthly-ladder panel, with $10,000 accounts.

The plan (rules, statistics, decision rule, sizing) was fixed before running. Results: reports/trend_rules.md,
CSVs reports/trend_*.csv, charts reports/fig_trend_*.png (model/report_trend.py).

Input: data/derived/pm_panel_band.parquet (Step 4 panel + PR #2 columns). Trend direction = the regime's: in Trending up
reaches are with the trend and dips against it; in Trending down the reverse.
Fills: bid = mid - h, ask = mid + h (h = 1c primary, 0.5c sensitivity); fee 0.01 p (1 - p) at the traded price.
Sell YES: net = bid - fee, edge = net - q, P&L = net - 1{YES}. Buy YES: cost = ask + fee, buyer edge = q - cost,
P&L = 1{YES} - cost. Rules: RULES below (each a sell mask and a buy mask on trending rows).
Part B's premise table (reports/trend_hist_premise.csv, model/trend_history.py) feeds criterion 5 of the decision rule.

Usage: python3 model/trend_bt.py
"""
import argparse, math, os, sys
from datetime import date, datetime, timedelta
import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE); sys.path.insert(0, ROOT)
from touchlib import fee                                                               # noqa: E402
from backtest_v2 import cluster_stats, REPORTS                                        # noqa: E402
from viewfree_bt import BAND, COINS, START_CASH, STAKE_PCT, settle_days, good_days       # noqa: E402
from trend_history import with_trend, TREND                                           # noqa: E402

HALF_SPREADS = (0.005, 0.01)
EPS = 1e-12
NONE = lambda x: np.zeros(len(x), bool)
W = lambda x: (x.with_trend == 1.0).to_numpy()
A = lambda x: (x.with_trend == 0.0).to_numpy()
E = lambda x, c: (x.edge >= c - EPS).to_numpy()
BE = lambda x, c: (x.bedge >= c - EPS).to_numpy()

# id -> (label, idea, sell mask, buy mask); masks act on trending rows of one half-spread
RULES = {
    "T0": ("Sell everything", "reference", lambda x: np.ones(len(x), bool), NONE),
    "T1": ("Market hurdle (edge > 0), both sides", "baseline", lambda x: (x.edge > 0).to_numpy(), NONE),
    "T1c": ("Edge >= 1c, both sides", "baseline", lambda x: E(x, 0.01), NONE),
    "A0": ("Sell every against-trend market", "1 reference", A, NONE),
    "A1": ("Against trend only, edge > 0", "1 sell only against the trend", lambda x: A(x) & (x.edge > 0).to_numpy(), NONE),
    "A1c": ("Against trend only, edge >= 1c", "1 sell only against the trend", lambda x: A(x) & E(x, 0.01), NONE),
    "B2": ("Against >= 1c, with trend >= 2c", "2 raise the bar with the trend", lambda x: (A(x) & E(x, 0.01)) | (W(x) & E(x, 0.02)), NONE),
    "B3": ("Against >= 1c, with trend >= 3c", "2 raise the bar with the trend", lambda x: (A(x) & E(x, 0.01)) | (W(x) & E(x, 0.03)), NONE),
    "C0": ("Buy YES on every with-trend market", "3 reference", NONE, W),
    "C1": ("Buy with-trend YES where ask + fee < fair", "3 buy where the ask is below fair", NONE, lambda x: W(x) & (x.bedge > 0).to_numpy()),
    "C1c": ("Buy with-trend YES where fair - ask - fee >= 1c", "3 buy where the ask is below fair", NONE, lambda x: W(x) & BE(x, 0.01)),
    "D1c": ("Sell edge >= 1c both sides + buy C1c", "3 buy as well as sell", lambda x: E(x, 0.01), lambda x: W(x) & BE(x, 0.01)),
    "D2c": ("Sell against trend >= 1c + buy C1c", "1 + 3", lambda x: A(x) & E(x, 0.01), lambda x: W(x) & BE(x, 0.01)),
    "E14": ("Edge >= 1c, 14 days or less to go", "4 shorter expiries only", lambda x: E(x, 0.01) & (x.T_days <= 14).to_numpy(), NONE),
    "E7": ("Edge >= 1c, 7 days or less to go", "4 shorter expiries only", lambda x: E(x, 0.01) & (x.T_days <= 7).to_numpy(), NONE),
}
REFERENCES = ("T0", "A0", "C0")
CANDIDATES = [r for r in RULES if r not in REFERENCES]
DIRECTIONS = ("Both trends",) + TREND
MIN_TRADES, MIN_MONTHS, MIN_T = 75, 10, 2.0


# ---------------------------------------------------------------- frames
def legs_frame(band):
    """Completed events with a smile fair value, one row per panel row x half-spread, with sell and buy quantities."""
    done = band[band.resolution.notna() & band.binance_hit_after.notna() & band.q_lv.notna()]
    out = []
    for hs in HALF_SPREADS:
        x = done.copy()
        x["half_spread_c"] = hs * 100
        x["bid"], x["ask"] = x.p_mid - hs, x.p_mid + hs
        x["net"] = x.bid - fee(x.bid); x["cost"] = x.ask + fee(x.ask)
        x["edge"] = x.net - x.q_lv; x["bedge"] = x.q_lv - x.cost
        res = x.resolution.astype(float)
        x["pnl_sell"] = x.net - res; x["pnl_buy"] = res - x.cost
        x["ok_sell"] = x.bid > 0.001; x["ok_buy"] = x.ask < 0.999
        out.append(x)
    fr = pd.concat(out)
    fr["with_trend"] = with_trend(fr.regime, fr.side)
    fr["trend_side"] = np.where(fr.with_trend == 1.0, "with trend", np.where(fr.with_trend == 0.0, "against trend", ""))
    fr["pool_cluster"] = fr.window_end
    fr["half"] = np.where(fr.window_end < "2025-12-01T12", "Dec 2024-Nov 2025", "Dec 2025-Nov 2026")
    return fr


def rule_trades(fr, rid):
    """Long frame of one rule's trades on trending rows: leg 'sell' (buy NO) or 'buy' (buy YES), pnl, edge, entry cost."""
    x = fr[fr.regime.isin(TREND)]
    _, _, fs, fb = RULES[rid]
    s = x[fs(x) & x.ok_sell.to_numpy()].assign(leg="sell")
    s = s.assign(pnl=s.pnl_sell, entry_cost=1.0 - s.bid + fee(s.bid))
    b = x[fb(x) & x.ok_buy.to_numpy()].assign(leg="buy")
    b = b.assign(pnl=b.pnl_buy, entry_cost=b.cost, edge=b.bedge)          # 'edge' = the traded leg's edge
    return pd.concat([s, b])


def stats_row(d, cluster_col):
    st = cluster_stats(d.pnl, d[cluster_col]) if len(d) else dict(mean=None, se=None, t=None, ess=None, clusters=0)
    pe = d.groupby(cluster_col).pnl.mean() if len(d) else pd.Series(dtype=float)
    pct = lambda v: None if v is None else v * 100
    return dict(trades=len(d), sells=int((d.leg == "sell").sum()) if len(d) else 0, buys=int((d.leg == "buy").sum()) if len(d) else 0,
                markets=d.market_id.nunique() if len(d) else 0, months=d.window_end.nunique() if len(d) else 0,
                clusters=st["clusters"], pnl_c=pct(st["mean"]), se_c=pct(st["se"]), t_stat=st["t"], ess=st["ess"],
                hit_pct=d.resolution.mean() * 100 if len(d) else None, edge_c=d.edge.mean() * 100 if len(d) else None,
                mid_c=d.p_mid.mean() * 100 if len(d) else None, days_left=d.T_days.mean() if len(d) else None,
                worst_cluster=pe.idxmin() if len(pe) else None, worst_cluster_pnl_c=pe.min() * 100 if len(pe) else None)


def by_rule(fr, extra_keys=(), rules=RULES):
    """One row per coin (and all coins pooled) x kind x half-spread x direction x rule [x extra keys]."""
    rows = []
    for rid in rules:
        tr = rule_trades(fr, rid)
        for (kind, hs), g in tr.groupby(["kind", "half_spread_c"]):
            for coin in COINS + ("All coins",):
                gc = g if coin == "All coins" else g[g.coin == coin]
                cl = "pool_cluster" if coin == "All coins" else "event"
                for direction in DIRECTIONS:
                    gd = gc if direction == "Both trends" else gc[gc.regime == direction]
                    groups = gd.groupby(list(extra_keys)) if extra_keys else [((), gd)]
                    for ek, ge in groups:
                        ek = ek if isinstance(ek, tuple) else (ek,)
                        rows.append(dict(coin=coin, kind=kind, half_spread_c=hs, direction=direction, **dict(zip(extra_keys, ek)),
                                         rule=rid, idea=RULES[rid][1], label=RULES[rid][0], **stats_row(ge, cl)))
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- $10,000 accounts
def simulate_legs(entries, marks, settle, calendar, start_cash=START_CASH, stake_pct=STAKE_PCT):
    """viewfree_bt.simulate with YES as well as NO positions. entries: {date: [(market_id, leg, cost per $1 payout)]},
    leg 'NO' or 'YES'; marks: {(market_id, date): YES mid}; settle: {market_id: (date, payoff per NO share)}; a YES share
    pays 1 - that. Order each day: settle, mark, enter (1% of the marked value each, scaled to cash if short)."""
    cash, pos, last_mark, rows = start_cash, {}, {}, []
    by_settle = {}
    for m, (d, _) in settle.items(): by_settle.setdefault(d, []).append(m)
    val = lambda m, leg, sh: sh * (last_mark.get(m, 0.0) if leg == "YES" else 1.0 - last_mark.get(m, 0.0))
    for d in calendar:
        for m in by_settle.get(d, []):
            pay_no = settle[m][1]
            for leg, pay in (("NO", pay_no), ("YES", 1.0 - pay_no)):
                if (m, leg) in pos: cash += pos.pop((m, leg)) * pay
        for (m, leg) in pos:
            p = marks.get((m, d))
            if p is not None: last_mark[m] = p
        open_val = sum(val(m, leg, sh) for (m, leg), sh in pos.items())
        value = cash + open_val
        todays = entries.get(d, [])
        capped = False
        if todays:
            stake = stake_pct * value
            scale = 1.0 if stake * len(todays) <= cash else max(cash, 0.0) / (stake * len(todays))
            capped = scale < 1.0
            for m, leg, cost in todays:
                amt = stake * scale
                pos[(m, leg)] = pos.get((m, leg), 0.0) + amt / cost
                last_mark.setdefault(m, marks.get((m, d), 0.0))
                cash -= amt
            open_val = sum(val(m, leg, sh) for (m, leg), sh in pos.items())
        rows.append(dict(date=d, cash=cash, open_value=open_val, value=cash + open_val, entries=len(todays), capped=capped))
    return pd.DataFrame(rows)


def stressed_pick_trades(fr):
    """The live Stressed rule (PR #2's R3c, Stressed only): sell where bid - fee - fair >= 1c and the regime is Stressed."""
    x = fr[(fr.regime == "Stressed") & fr.ok_sell & (fr.edge >= 0.01 - EPS)]
    return x.assign(leg="sell", entry_cost=1.0 - x.bid + fee(x.bid))


def equity_curves(fr, band):
    """Monthly ladders, mid +/- 1c. Book 'trend only' (the rule on trending days) and 'live book' (R3c in Stressed plus the
    rule on trending days; rule 'none' = R3c in Stressed alone). Per coin $10,000; 'All coins' = three $3,333.33 accounts."""
    done = band[(band.kind == "monthly") & band.resolution.notna() & band.binance_hit_after.notna()]
    f1 = fr[(fr.kind == "monthly") & (fr.half_spread_c == 1.0)]
    d0 = date.fromisoformat(f1.date.min())
    d1 = max(datetime.fromisoformat(w).date() for w in done.window_end.unique()) + timedelta(days=1)
    calendar = [d0 + timedelta(days=i) for i in range((d1 - d0).days + 1)]
    stressed = stressed_pick_trades(f1)
    books = [(rid, "trend only") for rid in RULES] + [(rid, "live book") for rid in ("none",) + tuple(CANDIDATES)]
    tr_by_rule = {rid: rule_trades(f1, rid) for rid in RULES}
    curves = []
    for coin in COINS:
        pc = done[done.coin == coin]
        marks = {(m, date.fromisoformat(d)): p for m, d, p in zip(pc.market_id, pc.date, pc.p_mid)}
        settle = settle_days(pc)
        st_c = stressed[stressed.coin == coin]
        for rid, book in books:
            parts = [] if rid == "none" else [tr_by_rule[rid][tr_by_rule[rid].coin == coin]]
            if book == "live book": parts.append(st_c)
            s = pd.concat(parts) if parts else stressed.iloc[:0]
            entries = {}
            for m, d, leg, c in zip(s.market_id, s.date, s.leg, s.entry_cost):
                entries.setdefault(date.fromisoformat(d), []).append((m, "NO" if leg == "sell" else "YES", c))
            for acct, cash0 in ((coin, START_CASH), ("All coins", START_CASH / 3)):
                c = simulate_legs(entries, marks, settle, calendar, start_cash=cash0)
                c["coin"], c["account"], c["rule"], c["book"] = coin, acct, rid, book
                curves.append(c)
    cv = pd.concat(curves, ignore_index=True)
    per_coin = cv[cv.account != "All coins"].drop(columns="account")
    combo = (cv[cv.account == "All coins"].groupby(["rule", "book", "date"], sort=False)
             .agg(cash=("cash", "sum"), open_value=("open_value", "sum"), value=("value", "sum"), entries=("entries", "sum"),
                  capped=("capped", "sum")).reset_index())
    combo["coin"] = "All coins"
    return pd.concat([per_coin, combo], ignore_index=True)


def summarise_equity(cv):
    """Per coin x rule x book, as viewfree_bt.equity_summary: daily returns on the calendar-day grid, annual return
    compounded, volatility and Sharpe from daily changes in the marked value (risk-free rate 0)."""
    labels = {**{k: v[0] for k, v in RULES.items()}, "none": "R3c in Stressed alone"}
    rows = []
    for (coin, rid, book), g in cv.groupby(["coin", "rule", "book"], sort=False):
        g = g.sort_values("date"); v = g.value.to_numpy()
        dd = (v / np.maximum.accumulate(v) - 1).min() * 100
        me = g.set_index(pd.to_datetime(g.date)).value.resample("ME").last()
        mret = me.pct_change(); mret.iloc[0] = me.iloc[0] / v[0] - 1
        dr = np.diff(v) / v[:-1]; years = (len(v) - 1) / 365.0
        vol = dr.std(ddof=1) * math.sqrt(365) if len(dr) > 1 else np.nan
        dep = g.open_value / g.value
        rows.append(dict(coin=coin, rule=rid, book=book, label=labels[rid], start_usd=START_CASH, final_usd=v[-1],
                         return_pct=(v[-1] / START_CASH - 1) * 100, years=years,
                         ann_return_pct=((v[-1] / START_CASH) ** (1 / years) - 1) * 100 if v[-1] > 0 else np.nan,
                         ann_vol_pct=vol * 100, sharpe=dr.mean() * 365 / vol if vol > 0 else np.nan,
                         max_drawdown_pct=dd, worst_month=mret.idxmin().strftime("%Y-%m"), worst_month_pct=mret.min() * 100,
                         mean_deployed_pct=dep.mean() * 100, peak_deployed_pct=dep.max() * 100,
                         days_traded=int((g.entries > 0).sum()), entries=int(g.entries.sum()), days_capped=int((g.capped > 0).sum())))
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- decision rule
def decision(tab, equity, premise):
    t = tab[(tab.kind == "monthly") & (tab.half_spread_c == 1.0)].set_index(["coin", "direction", "rule"])
    eq = equity[(equity.coin == "All coins") & (equity.book == "trend only")].set_index("rule")
    pr = premise.set_index("rule") if premise is not None else None
    rows = []
    for rid in CANDIDATES:
        p = t.loc[("All coins", "Both trends", rid)]
        coin_pos = [c for c in COINS if (c, "Both trends", rid) in t.index and (t.loc[(c, "Both trends", rid), "pnl_c"] or -1e9) > 0]
        dirs = {d: (t.loc[("All coins", d, rid), "pnl_c"] if ("All coins", d, rid) in t.index else None) for d in TREND}
        c1 = p.pnl_c is not None and p.pnl_c > 0 and p.t_stat is not None and p.t_stat >= MIN_T
        c2 = len(coin_pos) >= 2
        c3 = all(v is not None and v > 0 for v in dirs.values())
        c4 = p.trades >= MIN_TRADES and p.months >= MIN_MONTHS
        c5 = bool(pr.loc[rid, "holds"]) if pr is not None and rid in pr.index else None
        rows.append(dict(rule=rid, label=RULES[rid][0], idea=RULES[rid][1], pooled_pnl_c=p.pnl_c, pooled_t=p.t_stat,
                         c1_t_ge_2=c1, coins_positive=len(coin_pos), positive_in=" ".join(coin_pos), c2_two_coins=c2,
                         up_pnl_c=dirs["Trending up"], down_pnl_c=dirs["Trending down"], c3_both_directions=c3,
                         trades=int(p.trades), months=int(p.months), c4_sample=c4, c5_premise=c5,
                         qualifies=bool(c1 and c2 and c3 and c4 and (c5 is not False)),
                         sharpe_all_coins=eq.loc[rid, "sharpe"], final_all_coins=eq.loc[rid, "final_usd"],
                         max_dd_all_coins=eq.loc[rid, "max_drawdown_pct"]))
    out = pd.DataFrame(rows)
    q = out[out.qualifies]
    out["pick"] = False
    if len(q): out.loc[q.sharpe_all_coins.idxmax(), "pick"] = True
    return out


# ---------------------------------------------------------------- run
def main():
    band = pd.read_parquet(BAND)
    fr = legs_frame(band)
    fr = fr.merge(good_days(), on=["coin", "date"], how="left")
    mo = fr[fr.kind == "monthly"]
    T = {"trend_by_rule": by_rule(fr),
         "trend_halves": by_rule(mo, ("half",)),
         "trend_good_only": by_rule(fr[fr.day_quality == "good"]),
         "trend_by_side": by_rule(mo, ("leg", "trend_side"))}
    cv = equity_curves(fr, band)
    T["trend_equity_summary"] = summarise_equity(cv)
    pp = os.path.join(REPORTS, "trend_hist_premise.csv")
    premise = pd.read_csv(pp) if os.path.exists(pp) else None
    if premise is None: print("WARNING: reports/trend_hist_premise.csv missing: run model/trend_history.py first")
    T["trend_decision"] = decision(T["trend_by_rule"], T["trend_equity_summary"], premise)
    os.makedirs(REPORTS, exist_ok=True)
    for name, t in T.items(): t.to_csv(os.path.join(REPORTS, f"{name}.csv"), index=False, float_format="%.4g")
    cv.to_csv(os.path.join(REPORTS, "trend_equity_daily.csv.gz"), index=False, float_format="%.2f")
    pd.set_option("display.width", 250); pd.set_option("display.max_columns", 40)
    print(T["trend_decision"].round(3).to_string())
    m = T["trend_by_rule"]; m = m[(m.kind == "monthly") & (m.half_spread_c == 1.0)]
    print(m.pivot_table(index="rule", columns=["direction", "coin"], values="pnl_c", sort=False).round(2).to_string())
    e = T["trend_equity_summary"]
    print(e[e.coin == "All coins"][["rule", "book", "final_usd", "ann_return_pct", "ann_vol_pct", "sharpe", "max_drawdown_pct"]].round(2).to_string())
    return T, cv


if __name__ == "__main__":
    argparse.ArgumentParser().parse_args()
    main()

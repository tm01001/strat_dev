"""
stakes_bt.py - the live book at larger stakes: R3c in Stressed (bid - fee - smile fair >= 1c) plus E14 in Trending up /
Trending down (the same edge bar and 14 days or less to the window end), $10,000 accounts at 1%, 3%, 5% and 7% of the
account per entry, per coin and all coins. Results: reports/stakes.md, CSVs reports/stakes_*.csv, charts
reports/fig_stakes_*.png (model/report_stakes.py).

Everything except the stake is as in model/trend_bt.py's "live book" (PR #2/#3): monthly ladders, bid = mid - 1c, fee
0.01 p (1 - p), marks at the Polymarket mid at 12:00 UTC, touched markets worth 0 from the day after their last untouched
panel row (estimate). Each day: settle, mark, enter. Stake = the NO cost (the most the entry can lose) = stake% x the
account's marked value, so it compounds with the account.

Deployment cap (unchanged from the 1% backtests): no leverage. If a day's entries cost more than the cash on hand, all of
that day's stakes are scaled down pro rata to the cash. Cash never goes negative, so the account cannot go below zero;
ruin means the marked value falling towards 0. "Near ruin" here: the account below 50% of its start, or a drawdown worse
than -50% from its peak.

Two sizings:
  every day   every market-day that passes the rule is one entry, so a market that stays a pick for 10 days gets 10
              stakes (the rule of the 1% backtests; reproduces trend_bt's live book exactly at 1%).
  first only  one entry per market, on the first day it passes the rule (how the planned paper track record counts bets).

All-coins account: $10,000 split into three $3,333.33 sub-accounts (one per coin), not rebalanced, as before.

Usage: python3 model/stakes_bt.py
"""
import argparse, math, os, sys
from datetime import date, datetime, timedelta
import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE); sys.path.insert(0, ROOT)
from backtest_v2 import REPORTS                                                       # noqa: E402
from viewfree_bt import BAND, COINS, START_CASH, settle_days                           # noqa: E402
import trend_bt as tb                                                                  # noqa: E402

STAKES = (0.01, 0.03, 0.05, 0.07)
SWEEP = (0.01, 0.02, 0.03, 0.04, 0.05, 0.06, 0.07, 0.08, 0.09, 0.10, 0.12, 0.15, 0.20, 0.25, 0.30)
SHOCKS = (0.10, 0.20)              # instant moves for the stress estimate: the coin up or down by 10% / 20%
SIZINGS = {"every day": "every market-day that passes the rule is one entry (as in the 1% backtests)",
           "first only": "one entry per market, on its first signal day"}
NEAR_RUIN = 0.50
ACCOUNTS = COINS + ("All coins",)


# ---------------------------------------------------------------- entries
def live_book_trades(fr):
    """The live rules on monthly ladders at bid = mid - 1c: R3c in Stressed and E14 on trending days (both sell YES)."""
    f1 = fr[(fr.kind == "monthly") & (fr.half_spread_c == 1.0)]
    st = tb.stressed_pick_trades(f1).assign(rule="R3c Stressed")
    e14 = tb.rule_trades(f1, "E14").assign(rule="E14 Trending")
    lb = pd.concat([st, e14], ignore_index=True)
    assert (lb.leg == "sell").all() and not lb.duplicated(["market_id", "date"]).any()
    lb["pnl"] = lb.pnl_sell                                     # P&L per $1 payout (stressed_pick_trades leaves it unset)
    return lb.sort_values(["date", "coin", "market_id"]).reset_index(drop=True)


def sized(lb, sizing):
    return lb if sizing == "every day" else lb.drop_duplicates("market_id", keep="first")


def entries_by_day(trades):
    """{date: [(market_id, NO cost per $1 payout)]} in the order trend_bt.equity_curves builds them."""
    out = {}
    for m, d, c in zip(trades.market_id, trades.date, trades.entry_cost):
        out.setdefault(date.fromisoformat(d), []).append((m, c))
    return out


# ---------------------------------------------------------------- account
def simulate(entries, marks, settle, side, calendar, start_cash=START_CASH, stake_pct=0.01, barrier=None, spot=None):
    """trend_bt.simulate_legs for NO positions, with the extra columns needed for risk at larger stakes.
    entries {date: [(market_id, cost)]}; marks {(market_id, date): YES mid}; settle {market_id: (date, payoff per NO
    share)}; side {market_id: 'Reach' | 'Dip'}. Per day: settle, mark, enter (stake_pct x marked value each, all scaled
    pro rata to the cash if short). Columns: value, cash, open_value (after entries), open_cost (what the open positions
    cost: the account at cost = cash + open_cost, which moves only when a market settles), wanted / placed (stake before / after
    the cash cap), capped, lost_cost / lost_n (stake paid for markets settled at 0 that day), won_n, at_risk_reach /
    at_risk_dip (marked NO value of open positions per side, after entries), max_market (largest single position, marked).
    With barrier {market_id: level} and spot {date: spot at 12:00 UTC}: shock_up10 / shock_dn10 / shock_up20 / shock_dn20 =
    marked NO value of the open positions an instant move of that size would touch (stress estimate, after entries)."""
    cash, pos, basis, last_mark, rows = start_cash, {}, {}, {}, []
    S = spot[max(k for k in spot if k <= calendar[0])] if spot else None
    by_settle = {}
    for m, (d, _) in settle.items(): by_settle.setdefault(d, []).append(m)
    val = lambda m, sh: sh * (1.0 - last_mark.get(m, 0.0))
    for d in calendar:
        lost_cost, lost_n, won_n = 0.0, 0, 0
        for m in by_settle.get(d, []):
            if m in pos:
                pay = settle[m][1]
                cash += pos.pop(m) * pay
                b = basis.pop(m)
                if pay == 0.0: lost_cost += b; lost_n += 1
                else: won_n += 1
        for m in pos:
            p = marks.get((m, d))
            if p is not None: last_mark[m] = p
        value = cash + sum(val(m, sh) for m, sh in pos.items())
        todays = entries.get(d, [])
        wanted = placed = 0.0
        if todays:
            stake = stake_pct * value
            wanted = stake * len(todays)
            scale = 1.0 if wanted <= cash else max(cash, 0.0) / wanted
            for m, cost in todays:
                amt = stake * scale
                pos[m] = pos.get(m, 0.0) + amt / cost
                basis[m] = basis.get(m, 0.0) + amt
                last_mark.setdefault(m, marks.get((m, d), 0.0))
                cash -= amt; placed += amt
        mv = {m: val(m, sh) for m, sh in pos.items()}
        open_val = sum(mv.values())
        shock = {}
        if barrier is not None:
            S = spot.get(d, S)
            for x in SHOCKS:
                tag = f"{round(x * 100)}"
                shock["shock_up" + tag] = sum(v for m, v in mv.items() if side[m] == "Reach" and barrier[m] <= S * (1 + x))
                shock["shock_dn" + tag] = sum(v for m, v in mv.items() if side[m] == "Dip" and barrier[m] >= S * (1 - x))
        rows.append(dict(date=d, cash=cash, open_value=open_val, value=cash + open_val, open_cost=sum(basis.values()),
                         entries=len(todays),
                         capped=bool(todays) and placed < wanted * (1 - 1e-12), wanted=wanted, placed=placed,
                         lost_cost=lost_cost, lost_n=lost_n, won_n=won_n,
                         at_risk_reach=sum(v for m, v in mv.items() if side[m] == "Reach"),
                         at_risk_dip=sum(v for m, v in mv.items() if side[m] == "Dip"),
                         max_market=max(mv.values()) if mv else 0.0, **shock))
    return pd.DataFrame(rows)


def market_data(band):
    done = band[(band.kind == "monthly") & band.resolution.notna() & band.binance_hit_after.notna()]
    per = {}
    for coin in COINS:
        pc = done[done.coin == coin]
        bc = band[(band.coin == coin) & band.S0.notna()].groupby("date").S0.first()   # Binance spot, 12:00 UTC
        per[coin] = dict(marks={(m, date.fromisoformat(d)): p for m, d, p in zip(pc.market_id, pc.date, pc.p_mid)},
                         settle=settle_days(pc), side=dict(zip(pc.market_id, pc.side)),
                         barrier=dict(zip(pc.market_id, pc.B)), spot={date.fromisoformat(d): v for d, v in bc.items()})
    return done, per


def run_accounts(lb, band, stakes, sizings=tuple(SIZINGS)):
    """Daily frames for every (sizing, stake, account). Per coin $10,000; 'All coins' = sum of three $3,333.33 accounts."""
    done, per = market_data(band)
    fr1 = tb.legs_frame(band); fr1 = fr1[(fr1.kind == "monthly") & (fr1.half_spread_c == 1.0)]
    d0 = date.fromisoformat(fr1.date.min())                              # as trend_bt.equity_curves (21 Nov 2024)
    d1 = max(datetime.fromisoformat(w).date() for w in done.window_end.unique()) + timedelta(days=1)
    calendar = [d0 + timedelta(days=i) for i in range((d1 - d0).days + 1)]
    out = []
    for sizing in sizings:
        s = sized(lb, sizing)
        for coin in COINS:
            ent = entries_by_day(s[s.coin == coin]); p = per[coin]
            for pct in stakes:
                for acct, cash0 in ((coin, START_CASH), ("All coins", START_CASH / 3)):
                    c = simulate(ent, p["marks"], p["settle"], p["side"], calendar, start_cash=cash0, stake_pct=pct,
                                 barrier=p["barrier"], spot=p["spot"])
                    c["coin"], c["account"], c["sizing"], c["stake_pct"] = coin, acct, sizing, pct * 100
                    out.append(c)
    cv = pd.concat(out, ignore_index=True)
    per_coin = cv[cv.account != "All coins"].drop(columns="account")
    sub = cv[cv.account == "All coins"]
    num = ["cash", "open_value", "value", "open_cost", "entries", "wanted", "placed", "lost_cost", "lost_n", "won_n",
           "at_risk_reach", "at_risk_dip"] + [f"shock_{w}{round(x * 100)}" for x in SHOCKS for w in ("up", "dn")]
    combo = sub.groupby(["sizing", "stake_pct", "date"], sort=False)[num].sum()
    combo["capped"] = sub.groupby(["sizing", "stake_pct", "date"], sort=False).capped.sum()
    combo["max_market"] = sub.groupby(["sizing", "stake_pct", "date"], sort=False).max_market.max()
    combo = combo.reset_index(); combo["coin"] = "All coins"
    return pd.concat([per_coin, combo], ignore_index=True)


# ---------------------------------------------------------------- statistics
def summarise(cv, keys=("sizing", "stake_pct", "coin"), start=START_CASH):
    """One row per sizing x stake x account (or other keys). Daily returns on the calendar-day grid (Polymarket trades
    every day), annual return compounded, volatility and Sharpe from daily changes in the marked value, risk-free rate 0
    (as trend_bt)."""
    rows = []
    for kv, g in cv.groupby(list(keys), sort=False):
        g = g.sort_values("date").reset_index(drop=True); v = g.value.to_numpy()
        peak = np.maximum.accumulate(v); dd = v / peak - 1
        at_cost = (g.cash + g.open_cost).to_numpy()                      # open positions at cost until they settle
        me = g.set_index(pd.to_datetime(g.date)).value.resample("ME").last()
        mret = me.pct_change(); mret.iloc[0] = me.iloc[0] / start - 1
        dr = np.diff(v) / v[:-1]; years = (len(v) - 1) / 365.0
        vol = dr.std(ddof=1) * math.sqrt(365)
        dep = g.open_value / g.value
        prev = np.r_[start, v[:-1]]                                 # value before the day's settlements
        loss_pct = g.lost_cost / prev
        k = int(loss_pct.idxmax()); kd = int(np.argmin(dr)) + 1
        sig = g.entries > 0
        rows.append(dict(
            **dict(zip(keys, kv if isinstance(kv, tuple) else (kv,))), start_usd=start, final_usd=v[-1],
            return_pct=(v[-1] / start - 1) * 100, years=years,
            ann_return_pct=((v[-1] / start) ** (1 / years) - 1) * 100 if v[-1] > 0 else -100.0,
            ann_vol_pct=vol * 100, sharpe=dr.mean() * 365 / vol if vol > 0 else np.nan,
            max_drawdown_pct=dd.min() * 100, max_dd_trough=str(g.date.iloc[int(np.argmin(dd))]),
            max_drawdown_at_cost_pct=(at_cost / np.maximum.accumulate(at_cost) - 1).min() * 100,
            min_value_usd=v.min(), min_value_date=str(g.date.iloc[int(np.argmin(v))]),
            near_ruin=bool(v.min() < NEAR_RUIN * start or dd.min() < -NEAR_RUIN),
            worst_month=mret.idxmin().strftime("%Y-%m"), worst_month_pct=mret.min() * 100,
            months_down=int((mret < 0).sum()), months=int(len(mret)),
            mean_deployed_pct=dep.mean() * 100, peak_deployed_pct=dep.max() * 100,
            signal_days=int(sig.sum()), entries=int(g.entries.sum()),
            days_capped=int((g.capped > 0).sum()), capped_share_pct=(g.capped > 0).sum() / max(sig.sum(), 1) * 100,
            stake_cut_pct=(1 - g.placed.sum() / g.wanted.sum()) * 100 if g.wanted.sum() > 0 else 0.0,
            worst_day=str(g.date.iloc[kd]), worst_day_pct=dr.min() * 100,
            worst_cluster_date=str(g.date.iloc[k]), worst_cluster_markets=int(g.lost_n.iloc[k]),
            worst_cluster_usd=float(g.lost_cost.iloc[k]), worst_cluster_pct=float(loss_pct.iloc[k]) * 100,
            markets_lost=int(g.lost_n.sum()), markets_won=int(g.won_n.sum()),
            peak_at_risk_dip_pct=(g.at_risk_dip / g.value).max() * 100,
            peak_at_risk_reach_pct=(g.at_risk_reach / g.value).max() * 100,
            peak_one_market_pct=(g.max_market / g.value).max() * 100,
            **{f"peak_shock_{w}{round(x * 100)}_pct": (g[f"shock_{w}{round(x * 100)}"] / g.value).max() * 100
               for x in SHOCKS for w in ("up", "dn")}))
    return pd.DataFrame(rows)


def loss_clusters(cv, top=5):
    """The worst days for markets settled at 0 (touched together by one move), per sizing x stake x account."""
    rows = []
    for (sizing, pct, coin), g in cv.groupby(["sizing", "stake_pct", "coin"], sort=False):
        g = g.sort_values("date").reset_index(drop=True)
        prev = np.r_[START_CASH, g.value.to_numpy()[:-1]]
        g = g.assign(loss_pct=g.lost_cost / prev * 100)
        for _, r in g[g.lost_n > 0].nlargest(top, "loss_pct").iterrows():
            rows.append(dict(sizing=sizing, stake_pct=pct, coin=coin, date=str(r.date), markets=int(r.lost_n),
                             stake_lost_usd=r.lost_cost, stake_lost_pct=r.loss_pct))
    return pd.DataFrame(rows)


def check_against_trend_bt(cv):
    """At 1%, every-day sizing must reproduce trend_bt's live book (rule E14) exactly."""
    p = os.path.join(REPORTS, "trend_equity_daily.csv.gz")
    if not os.path.exists(p): return None
    ref = pd.read_csv(p)
    ref = ref[(ref.rule == "E14") & (ref.book == "live book")][["coin", "date", "value"]]
    mine = cv[(cv.sizing == "every day") & (cv.stake_pct == 1.0)][["coin", "date", "value"]].astype({"date": str})
    j = mine.merge(ref, on=["coin", "date"], suffixes=("", "_ref"))
    return float((j.value - j.value_ref).abs().max()), len(j)


# ---------------------------------------------------------------- run
def main():
    band = pd.read_parquet(BAND)
    lb = live_book_trades(tb.legs_frame(band))
    cv = run_accounts(lb, band, STAKES)
    sw = run_accounts(lb, band, SWEEP)
    chk = check_against_trend_bt(cv)
    if chk is not None:
        print(f"1% every-day vs trend_bt live book: max abs diff ${chk[0]:.2f} over {chk[1]} account-days")
        assert chk[0] < 0.01, "1% every-day sizing no longer matches trend_bt's live book"
    T = {"stakes_summary": summarise(cv), "stakes_sweep": summarise(sw[sw.coin == "All coins"]),
         "stakes_clusters": loss_clusters(cv)}
    ent = lb.assign(entries_per_market=lb.groupby("market_id").market_id.transform("size"))
    T["stakes_entries"] = (ent.groupby("coin").agg(market_days=("market_id", "size"), markets=("market_id", "nunique"),
                                                   max_entries_one_market=("entries_per_market", "max"))
                           .assign(mean_entries_per_market=lambda x: x.market_days / x.markets).reset_index())
    os.makedirs(REPORTS, exist_ok=True)
    for name, t in T.items(): t.to_csv(os.path.join(REPORTS, f"{name}.csv"), index=False, float_format="%.4g")
    cv.to_csv(os.path.join(REPORTS, "stakes_equity_daily.csv.gz"), index=False, float_format="%.2f")
    pd.set_option("display.width", 250); pd.set_option("display.max_columns", 50)
    cols = ["sizing", "stake_pct", "coin", "final_usd", "ann_return_pct", "ann_vol_pct", "sharpe", "max_drawdown_pct",
            "min_value_usd", "near_ruin", "worst_month_pct", "mean_deployed_pct", "days_capped", "stake_cut_pct",
            "worst_cluster_pct", "peak_at_risk_dip_pct"]
    print(T["stakes_summary"][cols].round(2).to_string())
    print(T["stakes_sweep"][cols].round(2).to_string())
    return T, cv


if __name__ == "__main__":
    argparse.ArgumentParser().parse_args()
    main()

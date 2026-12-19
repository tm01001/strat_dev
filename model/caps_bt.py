"""
caps_bt.py - risk caps on the live book: bet size (flat 1/3/5/7% or quarter Kelly) x entry rule x caps per market, per
coin and direction, and on the coin's whole book. Plan fixed before running: reports/caps_spec.md. Results:
reports/caps.md, CSVs reports/caps_*.csv, charts reports/fig_caps_*.png (model/report_caps.py).

Rules, fills, marks, settlement and accounts are those of model/stakes_bt.py (the 1% live book of PR #2/#3): the
all-coins account is three $3,333.33 sub-accounts, one per coin; every stake and cap is a share of that coin's
account, marked, on the day. Each day: settle, mark, enter. Caps only limit new bets (nothing is sold to get under one).
Exposure = marked value of open NO positions + what is spent today. Cuts each day: each bet to its market's room, each
coin-direction group pro rata to its room, the day pro rata to the book room, then to the cash.

Usage: python3 model/caps_bt.py
"""
import argparse, itertools, os, sys
from dataclasses import dataclass, asdict
from datetime import date, datetime, timedelta
import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE); sys.path.insert(0, ROOT)
from backtest_v2 import REPORTS                                                       # noqa: E402
from viewfree_bt import BAND, COINS, START_CASH                                        # noqa: E402
import trend_bt as tb                                                                  # noqa: E402
import stakes_bt as sb                                                                 # noqa: E402

EPS = 1e-12
KELLY_FRACTION = 0.25
SIZES = ("1%", "3%", "5%", "7%", "Kelly/4")
ENTRY = ("every day", "edge step", "first only")
MARKET_CAP = (None, 0.10)
DIR_CAP = (None, 0.25, 0.10)                     # ordered loose -> tight (for neighbours)
BOOK_CAP = (None, 0.50, 0.30)
EDGE_STEP = 0.01
BUDGETS = (15, 25)                               # drawdown limits L, % (decision rule)
TIE = 0.05
HALF_SPLIT = date(2025, 12, 1)


@dataclass(frozen=True)
class Variant:
    size: str = "3%"
    entry: str = "every day"
    market_cap: float = None
    dir_cap: float = None
    book_cap: float = None

    @property
    def id(self):
        f = lambda x: "-" if x is None else f"{x * 100:g}%"
        return f"{self.size} | {self.entry} | market {f(self.market_cap)} | coin-dir {f(self.dir_cap)} | book {f(self.book_cap)}"

    @property
    def n_caps(self):
        return (sum(c is not None for c in (self.market_cap, self.dir_cap, self.book_cap))
                + (self.entry != "every day") + (self.size == "Kelly/4"))


def grid():
    return [Variant(*v) for v in itertools.product(SIZES, ENTRY, MARKET_CAP, DIR_CAP, BOOK_CAP)]


# ---------------------------------------------------------------- account
def simulate_caps(entries, marks, settle, side, calendar, var, start_cash=START_CASH, barrier=None, spot=None, log=None):
    """stakes_bt.simulate with an entry rule, Kelly sizing and caps. entries {date: [(market_id, cost, edge, net)]};
    other inputs as stakes_bt.simulate. Same output columns; 'capped' = any cap or the cash cut a bet that day.
    log: optional list, gets (date, market_id, wanted, placed) for every bet the entry rule allowed."""
    cash, pos, basis, last_mark, rows = start_cash, {}, {}, {}, []
    entered, last_edge = set(), {}
    S = spot[max(k for k in spot if k <= calendar[0])] if spot else None
    by_settle = {}
    for m, (d, _) in settle.items(): by_settle.setdefault(d, []).append(m)
    val = lambda m, sh: sh * (1.0 - last_mark.get(m, 0.0))
    flat = None if var.size == "Kelly/4" else float(var.size.rstrip("%")) / 100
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
        mv = {m: val(m, sh) for m, sh in pos.items()}
        open_val = sum(mv.values()); value = cash + open_val
        todays = entries.get(d, [])
        wanted = placed = 0.0
        if todays:
            bets = []
            for m, cost, edge, net in todays:
                if var.entry == "first only" and m in entered: continue
                if var.entry == "edge step" and m in entered and edge < last_edge[m] + EDGE_STEP - EPS: continue
                amt0 = flat * value if flat is not None else max(0.0, KELLY_FRACTION * edge / net * value - basis.get(m, 0.0))
                wanted += amt0
                amt = amt0 if var.market_cap is None else min(amt0, max(0.0, var.market_cap * value - mv.get(m, 0.0)))
                bets.append([m, cost, edge, amt, amt0])
            if var.dir_cap is not None:
                for sd in ("Reach", "Dip"):
                    grp = [b for b in bets if side[b[0]] == sd]
                    want = sum(b[3] for b in grp)
                    room = max(0.0, var.dir_cap * value - sum(v for m, v in mv.items() if side[m] == sd))
                    if want > room:
                        for b in grp: b[3] *= room / want
            tot = sum(b[3] for b in bets)
            if var.book_cap is not None:
                room = max(0.0, var.book_cap * value - open_val)
                if tot > room:
                    for b in bets: b[3] *= room / tot
                    tot = room
            if tot > cash and tot > 0:
                for b in bets: b[3] *= max(cash, 0.0) / tot
            for m, cost, edge, amt, amt0 in bets:
                if log is not None: log.append((d, m, amt0, amt))
                if amt <= 1e-9: continue
                pos[m] = pos.get(m, 0.0) + amt / cost
                basis[m] = basis.get(m, 0.0) + amt
                last_mark.setdefault(m, marks.get((m, d), 0.0))
                cash -= amt; placed += amt
                entered.add(m); last_edge[m] = edge
        mv = {m: val(m, sh) for m, sh in pos.items()}
        open_val = sum(mv.values())
        shock = {}
        if barrier is not None:
            S = spot.get(d, S)
            for x in sb.SHOCKS:
                tag = f"{round(x * 100)}"
                shock["shock_up" + tag] = sum(v for m, v in mv.items() if side[m] == "Reach" and barrier[m] <= S * (1 + x))
                shock["shock_dn" + tag] = sum(v for m, v in mv.items() if side[m] == "Dip" and barrier[m] >= S * (1 - x))
        rows.append(dict(date=d, cash=cash, open_value=open_val, value=cash + open_val, open_cost=sum(basis.values()),
                         entries=len(todays), capped=bool(todays) and placed < wanted * (1 - 1e-12) - 1e-9,
                         wanted=wanted, placed=placed, lost_cost=lost_cost, lost_n=lost_n, won_n=won_n,
                         at_risk_reach=sum(v for m, v in mv.items() if side[m] == "Reach"),
                         at_risk_dip=sum(v for m, v in mv.items() if side[m] == "Dip"),
                         max_market=max(mv.values()) if mv else 0.0, **shock))
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- runs
def setup():
    band = pd.read_parquet(BAND)
    fr = tb.legs_frame(band)
    lb = sb.live_book_trades(fr)
    done, per = sb.market_data(band)
    f1 = fr[(fr.kind == "monthly") & (fr.half_spread_c == 1.0)]
    d0 = date.fromisoformat(f1.date.min())
    d1 = max(datetime.fromisoformat(w).date() for w in done.window_end.unique()) + timedelta(days=1)
    calendar = [d0 + timedelta(days=i) for i in range((d1 - d0).days + 1)]
    ent = {}
    for coin in COINS:
        e = {}
        x = lb[lb.coin == coin]
        for m, d, c, ed, n in zip(x.market_id, x.date, x.entry_cost, x.edge, x.net):
            e.setdefault(date.fromisoformat(d), []).append((m, c, ed, n))
        ent[coin] = e
    return lb, per, calendar, ent


def run_variant(var, per, calendar, ent):
    """Daily frames: one $10,000 account per coin and the all-coins account (three $3,333.33 sub-accounts summed)."""
    out = []
    for coin in COINS:
        p = per[coin]
        for acct, cash0 in ((coin, START_CASH), ("All coins", START_CASH / 3)):
            c = simulate_caps(ent[coin], p["marks"], p["settle"], p["side"], calendar, var, start_cash=cash0,
                              barrier=p["barrier"], spot=p["spot"])
            c["coin"], c["account"] = coin, acct
            out.append(c)
    cv = pd.concat(out, ignore_index=True)
    per_coin = cv[cv.account != "All coins"].drop(columns="account")
    sub = cv[cv.account == "All coins"]
    num = ["cash", "open_value", "value", "open_cost", "entries", "wanted", "placed", "lost_cost", "lost_n", "won_n",
           "at_risk_reach", "at_risk_dip"] + [f"shock_{w}{round(x * 100)}" for x in sb.SHOCKS for w in ("up", "dn")]
    combo = sub.groupby("date", sort=False)[num].sum()
    combo["capped"] = sub.groupby("date", sort=False).capped.sum()
    combo["max_market"] = sub.groupby("date", sort=False).max_market.max()
    combo = combo.reset_index(); combo["coin"] = "All coins"
    res = pd.concat([per_coin, combo], ignore_index=True)
    res["variant"] = var.id
    return res


def blocked_vs_placed(var, lb, per, calendar, ent):
    """Where a variant's cuts fell: dollar-weighted P&L per $1 staked on what it placed and on what the caps (or the
    cash) cut, using each entry's eventual P&L (all-coins sub-accounts; derived)."""
    ret = {(m, date.fromisoformat(d)): r for m, d, r in zip(lb.market_id, lb.date, lb.pnl / lb.entry_cost)}
    nth = {(m, date.fromisoformat(d)): n for m, d, n in zip(lb.market_id, lb.date, lb.groupby("market_id").cumcount() + 1)}
    rows = []
    for coin in COINS:
        p, log = per[coin], []
        simulate_caps(ent[coin], p["marks"], p["settle"], p["side"], calendar, var, start_cash=START_CASH / 3, log=log)
        for d, m, want, got in log:
            rows.append(dict(coin=coin, ret=ret[(m, d)], nth=nth[(m, d)], placed=got, cut=want - got))
    x = pd.DataFrame(rows)
    w = lambda a: float((x.ret * x[a]).sum() / x[a].sum() * 100) if x[a].sum() > 0 else np.nan
    later = x[x.nth > 1]
    return dict(variant=var.id, placed_usd=x.placed.sum(), cut_usd=x.cut.sum(), cut_share_pct=x.cut.sum() / (x.placed.sum() + x.cut.sum()) * 100,
                placed_ret_c=w("placed"), cut_ret_c=w("cut"),
                cut_on_later_entries_pct=later.cut.sum() / x.cut.sum() * 100 if x.cut.sum() > 0 else np.nan)


def halves(cv_all):
    """Annual return in each half of the all-coins curve (split at 1 Dec 2025)."""
    g = cv_all.sort_values("date"); d = pd.to_datetime(g.date).dt.date.to_numpy(); v = g.value.to_numpy()
    k = int(np.searchsorted(d, HALF_SPLIT))
    ann = lambda a, b, n: ((b / a) ** (365.0 / n) - 1) * 100
    return ann(v[0], v[k], k), ann(v[k], v[-1], len(v) - 1 - k)


def evaluate(variants, per, calendar, ent, keep=()):
    summ, keep_cv = [], []
    for i, var in enumerate(variants, 1):
        cv = run_variant(var, per, calendar, ent)
        s = sb.summarise(cv, keys=("variant", "coin"))
        h1, h2 = halves(cv[cv.coin == "All coins"])
        s = s.assign(**{k: v for k, v in asdict(var).items()}, n_caps=var.n_caps, half1_ann_pct=np.nan, half2_ann_pct=np.nan)
        s.loc[s.coin == "All coins", ["half1_ann_pct", "half2_ann_pct"]] = (h1, h2)
        summ.append(s)
        if var.id in keep: keep_cv.append(cv)
        if i % 30 == 0: print("variants", i, "/", len(variants), flush=True)
    return pd.concat(summ, ignore_index=True), (pd.concat(keep_cv, ignore_index=True) if keep_cv else None)


def variant_table(summ):
    """One row per variant: the all-coins statistics plus per-coin near-ruin flags and eligibility for each budget."""
    a = summ[summ.coin == "All coins"].set_index("variant")
    pc = summ[summ.coin != "All coins"]
    a["coins_near_ruin"] = pc.groupby("variant").apply(lambda g: " ".join(g.coin[g.near_ruin]), include_groups=False)
    a["worst_coin_dd_pct"] = pc.groupby("variant").max_drawdown_pct.min()
    for L in BUDGETS:
        a[f"eligible_{L}"] = ((a.max_drawdown_pct >= -L) & ~a.near_ruin & (a.coins_near_ruin == "")
                              & (a.half1_ann_pct > 0) & (a.half2_ann_pct > 0))
    return a.reset_index()


def pick(vt, L):
    e = vt[vt[f"eligible_{L}"]] if L is not None else vt[~vt.near_ruin & (vt.coins_near_ruin == "")]
    if e.empty: return None
    top = e.sharpe.max()
    tied = e[e.sharpe >= top - TIE].sort_values(["n_caps", "ann_return_pct"], ascending=[True, False])
    return tied.iloc[0]


def neighbours(var):
    out = []
    lv = dict(size=SIZES[:4], entry=ENTRY, market_cap=MARKET_CAP, dir_cap=DIR_CAP, book_cap=BOOK_CAP)
    for k, levels in lv.items():
        cur = getattr(var, k)
        if cur not in levels: continue
        i = levels.index(cur)
        for j in (i - 1, i + 1):
            if 0 <= j < len(levels): out.append(Variant(**{**asdict(var), k: levels[j]}))
    return out


def single_caps(size):
    """The uncapped variant at this size, then each setting moved on its own."""
    base = Variant(size=size)
    vs = [base, Variant(size=size, entry="edge step"), Variant(size=size, entry="first only")]
    vs += [Variant(size=size, market_cap=m) for m in MARKET_CAP if m is not None]
    vs += [Variant(size=size, dir_cap=c) for c in DIR_CAP if c is not None]
    vs += [Variant(size=size, book_cap=b) for b in BOOK_CAP if b is not None]
    return vs


def main():
    lb, per, calendar, ent = setup()
    variants = grid()
    singles = {s: single_caps(s) for s in ("3%", "5%", "7%")}
    keep = {v.id for vs in singles.values() for v in vs}
    summ, _ = evaluate(variants, per, calendar, ent)
    vt = variant_table(summ)
    picks = {L: pick(vt, L) for L in BUDGETS + (None,)}
    best3 = vt[(vt["size"] == "3%") & ~vt.near_ruin & (vt.coins_near_ruin == "")].sort_values("sharpe", ascending=False).iloc[0]
    dec = []
    for L, r in picks.items():
        if r is None: continue
        dec.append(dict(budget=("none" if L is None else f"{L}%"), variant=r.variant, sharpe=r.sharpe,
                        ann_return_pct=r.ann_return_pct, max_drawdown_pct=r.max_drawdown_pct, n_caps=r.n_caps,
                        eligible=int(vt[f"eligible_{L}"].sum()) if L is not None else int((~vt.near_ruin & (vt.coins_near_ruin == "")).sum())))
    dec.append(dict(budget="best 3%", variant=best3.variant, sharpe=best3.sharpe, ann_return_pct=best3.ann_return_pct,
                    max_drawdown_pct=best3.max_drawdown_pct, n_caps=best3.n_caps, eligible=None))
    dec = pd.DataFrame(dec)
    # robustness: neighbours of each pick
    by_id = {v.id: v for v in variants}
    nb = []
    for _, r in dec.iterrows():
        for n in neighbours(by_id[r.variant]):
            x = vt[vt.variant == n.id].iloc[0]
            nb.append(dict(pick=r.budget, pick_variant=r.variant, neighbour=n.id, sharpe=x.sharpe,
                           ann_return_pct=x.ann_return_pct, max_drawdown_pct=x.max_drawdown_pct,
                           near_ruin=bool(x.near_ruin or x.coins_near_ruin != "")))
    nb = pd.DataFrame(nb)
    # daily curves for the picks, the singles and the uncapped baselines
    keep |= set(dec.variant) | {Variant(size=s).id for s in SIZES}
    _, cv = evaluate([by_id[i] for i in sorted(keep)], per, calendar, ent, keep=keep)
    blk = pd.DataFrame([blocked_vs_placed(v, lb, per, calendar, ent) for v in singles["3%"]])
    T = {"caps_summary": summ, "caps_variants": vt, "caps_decision": dec, "caps_neighbours": nb, "caps_blocked_3pct": blk,
         "caps_singles": vt[vt.variant.isin([v.id for vs in singles.values() for v in vs])]}
    for name, t in T.items(): t.to_csv(os.path.join(REPORTS, f"{name}.csv"), index=False, float_format="%.4g")
    cv.to_csv(os.path.join(REPORTS, "caps_equity_daily.csv.gz"), index=False, float_format="%.2f")
    pd.set_option("display.width", 250); pd.set_option("display.max_columns", 30); pd.set_option("display.max_colwidth", 80)
    print(dec.round(3).to_string())
    cols = ["variant", "final_usd", "ann_return_pct", "ann_vol_pct", "sharpe", "max_drawdown_pct", "worst_month_pct",
            "mean_deployed_pct", "coins_near_ruin", "half1_ann_pct", "half2_ann_pct"]
    print(T["caps_singles"][cols].round(2).to_string())
    print(blk.round(2).to_string())
    return T, cv


if __name__ == "__main__":
    argparse.ArgumentParser().parse_args()
    main()

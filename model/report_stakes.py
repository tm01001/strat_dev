"""
report_stakes.py - charts and generated tables for reports/stakes.md, from reports/stakes_*.csv (model/stakes_bt.py).

Writes reports/fig_stakes_equity.png (all coins: account value and drawdown per stake, both sizings),
reports/fig_stakes_equity_by_coin.png (one $10,000 account per coin), reports/fig_stakes_sweep.png (all coins: final
value and worst drawdown against the stake, 1% to 30%) and reports/stakes_tables.md.
Usage: python3 model/report_stakes.py
"""
import os, sys
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
from matplotlib.ticker import FuncFormatter

HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE); sys.path.insert(0, ROOT)
from report_v2 import md                                                       # noqa: E402
from report_vf import SLOT, GRAY, INK, INK2, usd                               # noqa: E402  (also sets the shared rcParams)
from stakes_bt import STAKES, SIZINGS, NEAR_RUIN                               # noqa: E402

REP = os.path.join(ROOT, "reports")
COINS = ["BTC", "ETH", "SOL"]
PCTS = [round(s * 100) for s in STAKES]
# ordinal blue ramp (reference palette steps 250/400/550/700; validated --ordinal on white): darker = larger stake
RAMP = dict(zip(PCTS, ["#84b9f3", "#338ced", "#1b64be", "#0e3d7e"]))
SIZE_COL = {"every day": SLOT[0], "first only": SLOT[1]}
TITLE = {"every day": "Every signal day is an entry (as in the 1% backtests)",
         "first only": "One entry per market, on its first signal day"}
NOTE = ("Live rules: R3c (edge ≥ 1c) in Stressed + E14 (edge ≥ 1c, ≤ 14 days left) in Trending up/down. Stake = NO cost = "
        "stake% of the marked account, no leverage (a day's stakes scaled down to the cash on hand). Bid = mid − 1c, fee "
        "0.01·p·(1−p). Polymarket monthly ladders at 12:00 UTC, 21 Nov 2024 – 1 Dec 2026 (derived).")
pct_fmt = FuncFormatter(lambda v, _: f"{v:.0f}%")


def load():
    cv = pd.read_csv(os.path.join(REP, "stakes_equity_daily.csv.gz"), parse_dates=["date"])
    T = {n: pd.read_csv(os.path.join(REP, f"{n}.csv")) for n in ("stakes_summary", "stakes_sweep", "stakes_clusters", "stakes_entries")}
    return cv, T


def series(cv, coin, sizing, pct):
    return cv[(cv.coin == coin) & (cv.sizing == sizing) & (cv.stake_pct == pct)].sort_values("date")


def style_time(ax):
    ax.xaxis.set_major_locator(mdates.MonthLocator(bymonth=(1, 4, 7, 10)))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %y"))
    ax.tick_params(axis="x", labelsize=7)


def end_labels(ax, x_end, ends, fmt):
    """Direct labels at the right edge in text ink, nudged apart; a dot in the series colour carries identity."""
    ends.sort(key=lambda e: e[0]); lo, hi = ax.get_ylim(); gap = (hi - lo) * 0.065; prev = -1e18
    for v, txt, col in ends:
        y = max(v, prev + gap); prev = y
        ax.annotate(f"{txt}  {fmt(v)}", (x_end + pd.Timedelta(days=8), y), color=INK, fontsize=7.5, va="center",
                    annotation_clip=False)
        ax.plot([x_end + pd.Timedelta(days=1)], [v], marker="o", ms=4, color=RAMP[int(txt.rstrip("%"))], clip_on=False)


def fig_equity(cv):
    fig, axes = plt.subplots(2, 2, figsize=(11, 6.6), sharex=True, sharey="row", gridspec_kw=dict(height_ratios=[1.6, 1]))
    for j, sizing in enumerate(SIZINGS):
        a, b = axes[0, j], axes[1, j]
        ends, dends = [], []
        for pct in PCTS:
            g = series(cv, "All coins", sizing, pct)
            dd = (g.value / g.value.cummax() - 1) * 100
            a.plot(g.date, g.value, color=RAMP[pct], lw=2, label=f"{pct}% per entry")
            b.plot(g.date, dd, color=RAMP[pct], lw=1.6)
            ends.append((g.value.iloc[-1], f"{pct}%", RAMP[pct]))
            dends.append((dd.min(), f"{pct}%", RAMP[pct]))
        a.axhline(10000, color=INK2, lw=0.8); a.axhline(10000 * NEAR_RUIN, color=INK2, lw=0.8, ls=(0, (4, 3)))
        a.yaxis.set_major_formatter(usd)
        a.set_title(TITLE[sizing], loc="left", fontsize=9.5)
        b.axhline(-NEAR_RUIN * 100, color=INK2, lw=0.8, ls=(0, (4, 3)))
        b.text(cv.date.min(), -NEAR_RUIN * 100 + 2, "−50% from peak: near ruin", fontsize=7, color=INK2)
        b.yaxis.set_major_formatter(pct_fmt); b.set_ylim(-80, 3)
        style_time(b)
        x_end = cv.date.max()
        a.set_ylim(0, 33000); end_labels(a, x_end, ends, lambda v: f"${v:,.0f}")
        b.text(0.99, 0.04, "Worst drawdown:  " + "   ".join(f"{t} {v:.0f}%" for v, t, _ in sorted(dends, key=lambda e: int(e[1][:-1]))),
               transform=b.transAxes, ha="right", fontsize=7.5, color=INK)
    axes[0, 0].text(cv.date.min(), 10000 * NEAR_RUIN + 400, "half the $10,000 start", fontsize=7, color=INK2)
    axes[0, 0].set_ylabel("Account value"); axes[1, 0].set_ylabel("Below previous peak")
    axes[0, 0].legend(loc="upper left", fontsize=7.5, frameon=False)
    fig.suptitle("$10,000 split across BTC, ETH and SOL, live rules at 1%, 3%, 5% and 7% of the account per entry (derived)",
                 x=0.01, ha="left", fontsize=10.5)
    fig.text(0.01, 0.005, NOTE, fontsize=6.5, color=INK2, wrap=True)
    fig.tight_layout(rect=(0, 0.035, 0.93, 0.96))
    fig.savefig(os.path.join(REP, "fig_stakes_equity.png")); plt.close(fig)


def fig_by_coin(cv, S):
    global YMAX
    YMAX = float(np.ceil(cv[cv.coin != "All coins"].value.max() * 1.05 / 5000) * 5000)
    fig, axes = plt.subplots(3, 2, figsize=(11, 8.4), sharex=True, sharey=True)
    for i, coin in enumerate(COINS):
        for j, sizing in enumerate(SIZINGS):
            ax = axes[i, j]; ends = []
            for pct in PCTS:
                g = series(cv, coin, sizing, pct)
                ax.plot(g.date, g.value, color=RAMP[pct], lw=1.8, label=f"{pct}%")
                r = S[(S.coin == coin) & (S.sizing == sizing) & (S.stake_pct == pct)].iloc[0]
                flag = " ⚠" if r.near_ruin else ""
                ends.append((g.value.iloc[-1], f"{pct}%", RAMP[pct], f"DD {r.max_drawdown_pct:.0f}%{flag}"))
            ax.axhline(10000, color=INK2, lw=0.8); ax.axhline(10000 * NEAR_RUIN, color=INK2, lw=0.8, ls=(0, (4, 3)))
            ax.yaxis.set_major_formatter(usd); ax.set_ylim(0, YMAX)
            style_time(ax)
            ends.sort(key=lambda e: e[0]); prev = -1e18; x_end = cv.date.max()
            for v, txt, col, dd in ends:
                y = max(v, prev + YMAX * 0.075); prev = y
                ax.annotate(f"{txt}  ${v:,.0f}  {dd}", (x_end + pd.Timedelta(days=8), y), color=INK, fontsize=7,
                            va="center", annotation_clip=False)
                ax.plot([x_end + pd.Timedelta(days=1)], [v], marker="o", ms=3.5, color=col, clip_on=False)
            ax.set_title(f"{coin}: {TITLE[sizing][0].lower() + TITLE[sizing][1:]}", loc="left", fontsize=9)
    axes[0, 0].legend(loc="upper left", fontsize=7, frameon=False, title="stake per entry", title_fontsize=7)
    fig.suptitle("One $10,000 account per coin, live rules at each stake. DD = worst drawdown from the peak; "
                 "⚠ = more than half the peak lost (derived)", x=0.01, ha="left", fontsize=10)
    fig.text(0.01, 0.005, NOTE, fontsize=6.5, color=INK2, wrap=True)
    fig.tight_layout(rect=(0, 0.03, 0.86, 0.965))
    fig.savefig(os.path.join(REP, "fig_stakes_equity_by_coin.png")); plt.close(fig)


def fig_sweep(W):
    fig, (a, b) = plt.subplots(1, 2, figsize=(11, 3.9))
    for sizing in SIZINGS:
        g = W[W.sizing == sizing].sort_values("stake_pct")
        for ax, col in ((a, "final_usd"), (b, "max_drawdown_pct")):
            ax.plot(g.stake_pct, g[col], color=SIZE_COL[sizing], lw=2, marker="o", ms=3.5,
                    label=TITLE[sizing][0].lower() + TITLE[sizing][1:] if ax is a else None)
            h = g[g.stake_pct.isin(PCTS)]
            ax.plot(h.stake_pct, h[col], ls="none", marker="o", ms=8, mfc=SIZE_COL[sizing], mec="white", mew=1.5)
    a.axhline(10000, color=INK2, lw=0.8); a.yaxis.set_major_formatter(usd)
    a.set_title("Final value of the $10,000 all-coins account", loc="left", fontsize=9.5)
    b.axhline(-NEAR_RUIN * 100, color=INK2, lw=0.8, ls=(0, (4, 3)))
    b.text(30, -NEAR_RUIN * 100 + 2, "near ruin: −50%", fontsize=7, color=INK2, ha="right")
    b.yaxis.set_major_formatter(pct_fmt); b.set_ylim(-100, 0)
    b.set_title("Worst drawdown from the peak", loc="left", fontsize=9.5)
    for ax in (a, b):
        ax.set_xlabel("Stake per entry, % of the account"); ax.xaxis.set_major_formatter(pct_fmt)
        for p in PCTS: ax.axvline(p, color=GRAY, lw=0.6, alpha=0.5, zorder=0)
    a.legend(loc="lower center", fontsize=7.5, frameon=False)
    fig.suptitle("Stake sweep, all coins, 1% to 30% per entry (in-sample; big dots = 1%, 3%, 5%, 7%; derived)",
                 x=0.01, ha="left", fontsize=10.5)
    fig.text(0.01, 0.01, NOTE, fontsize=6.5, color=INK2, wrap=True)
    fig.tight_layout(rect=(0, 0.06, 1, 0.94))
    fig.savefig(os.path.join(REP, "fig_stakes_sweep.png")); plt.close(fig)


# ---------------------------------------------------------------- tables
def fmt_summary(S):
    x = S.copy()
    out = pd.DataFrame({
        "sizing": x.sizing, "stake": x.stake_pct.map(lambda v: f"{v:g}%"), "account": x.coin,
        "final": x.final_usd.map(lambda v: f"${v:,.0f}"), "annual return": x.ann_return_pct.map(lambda v: f"{v:+.1f}%"),
        "volatility": x.ann_vol_pct.map(lambda v: f"{v:.1f}%"), "Sharpe": x.sharpe.map(lambda v: f"{v:.2f}"),
        "max drawdown": x.max_drawdown_pct.map(lambda v: f"{v:.1f}%"),
        "max drawdown at cost": x.max_drawdown_at_cost_pct.map(lambda v: f"{v:.1f}%"),
        "lowest value": [f"${v:,.0f} ({d})" for v, d in zip(x.min_value_usd, x.min_value_date)],
        "near ruin": x.near_ruin.map({True: "**YES**", False: "no"}),
        "worst month": [f"{m}, {v:.1f}%" for m, v in zip(x.worst_month, x.worst_month_pct)],
        "worst day": [f"{d}, {v:.1f}%" for d, v in zip(x.worst_day, x.worst_day_pct)],
        "avg deployed": x.mean_deployed_pct.map(lambda v: f"{v:.1f}%"),
        "peak deployed": x.peak_deployed_pct.map(lambda v: f"{v:.0f}%"),
        "cap binds (days, % of signal days)": [f"{d} ({s:.0f}%)" for d, s in zip(x.days_capped, x.capped_share_pct)],
        "stake cut by cap": x.stake_cut_pct.map(lambda v: f"{v:.1f}%")})
    return out


def fmt_risk(S):
    x = S.copy()
    return pd.DataFrame({
        "sizing": x.sizing, "stake": x.stake_pct.map(lambda v: f"{v:g}%"), "account": x.coin,
        "worst loss cluster (date, markets touched, stake lost, % of account)":
            [f"{d}, {n}, ${u:,.0f}, {p:.1f}%" for d, n, u, p in zip(x.worst_cluster_date, x.worst_cluster_markets,
                                                                    x.worst_cluster_usd, x.worst_cluster_pct)],
        "largest single market": x.peak_one_market_pct.map(lambda v: f"{v:.0f}%"),
        "peak on dip levels": x.peak_at_risk_dip_pct.map(lambda v: f"{v:.0f}%"),
        "peak on reach levels": x.peak_at_risk_reach_pct.map(lambda v: f"{v:.0f}%"),
        "instant +10%": x.peak_shock_up10_pct.map(lambda v: f"{v:.0f}%"),
        "instant −10%": x.peak_shock_dn10_pct.map(lambda v: f"{v:.0f}%"),
        "instant +20%": x.peak_shock_up20_pct.map(lambda v: f"{v:.0f}%"),
        "instant −20%": x.peak_shock_dn20_pct.map(lambda v: f"{v:.0f}%"),
        "markets lost / won": [f"{a} / {b}" for a, b in zip(x.markets_lost, x.markets_won)]})


def write_tables(T):
    S, W, C, E = T["stakes_summary"], T["stakes_sweep"], T["stakes_clusters"], T["stakes_entries"]
    order = {"All coins": 0, "BTC": 1, "ETH": 2, "SOL": 3}
    S = S.assign(_o=S.coin.map(order)).sort_values(["sizing", "_o", "stake_pct"]).drop(columns="_o")
    parts = ["# Live rules at larger stakes: all tables (generated by model/report_stakes.py)", "",
             "All figures derived from Polymarket mids at 12:00 UTC and Deribit smiles; the stress columns are estimates.",
             "Sharpe from daily changes in the marked value, calendar days, risk-free rate 0. Near ruin = account below "
             "50% of its $10,000 start or a drawdown worse than −50% from its peak (marked). Max drawdown at cost: open "
             "positions held at what they cost until they settle, so paper gains on open markets don't set the peak.", ""]
    for sizing in SIZINGS:
        s = S[S.sizing == sizing]
        parts += [f"## {TITLE[sizing]}: returns and drawdowns", "", md(fmt_summary(s).drop(columns="sizing")), "",
                  f"## {TITLE[sizing]}: concentration and stress", "",
                  "Stake lost = what was paid for markets settled at 0 that day (markets touched together by one move). "
                  "Peak on dip / reach levels = the largest share of the account ever held in NO on that side. Instant "
                  "±10% / ±20% = the largest share of the account that a sudden move of that size would have touched "
                  "(all coins moving together in the all-coins account; estimate).", "",
                  md(fmt_risk(s).drop(columns="sizing")), ""]
    w = W.sort_values(["sizing", "stake_pct"])
    parts += ["## Stake sweep, all-coins account (in-sample)", "",
              md(fmt_summary(w)[["sizing", "stake", "final", "annual return", "volatility", "Sharpe", "max drawdown",
                                 "max drawdown at cost",
                                 "lowest value", "near ruin", "worst month", "avg deployed",
                                 "cap binds (days, % of signal days)", "stake cut by cap"]]), ""]
    c = C[C.stake_pct.isin(PCTS)].copy()
    c["stake"] = c.stake_pct.map(lambda v: f"{v:g}%"); c["stake lost"] = c.stake_lost_usd.map(lambda v: f"${v:,.0f}")
    c["% of account"] = c.stake_lost_pct.map(lambda v: f"{v:.1f}%")
    parts += ["## The five worst loss clusters per account and stake", "",
              md(c[["sizing", "stake", "coin", "date", "markets", "stake lost", "% of account"]]), ""]
    parts += ["## Entries per market (live rules, monthly ladders)", "", md(E, floatfmt=2), ""]
    open(os.path.join(REP, "stakes_tables.md"), "w").write("\n".join(parts))


def main():
    cv, T = load()
    fig_equity(cv)
    fig_by_coin(cv, T["stakes_summary"])
    fig_sweep(T["stakes_sweep"])
    write_tables(T)
    print("wrote reports/fig_stakes_*.png and reports/stakes_tables.md")


if __name__ == "__main__":
    main()

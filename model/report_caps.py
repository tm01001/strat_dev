"""
report_caps.py - charts and generated tables for reports/caps.md, from reports/caps_*.csv (model/caps_bt.py).

Writes reports/fig_caps_3pct.png (all coins at 3%: uncapped vs the main cap choices, value and drawdown),
reports/fig_caps_sharpe.png (Sharpe for each cap on its own at 3%, 5%, 7%), reports/fig_caps_frontier.png (annual
return vs worst drawdown for all 270 variants), reports/fig_caps_by_coin.png (per coin, 3% uncapped vs 3% + market cap)
and reports/caps_tables.md.
Usage: python3 model/report_caps.py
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
from report_vf import GRAY, INK, INK2, usd                                     # noqa: E402  (also sets the shared rcParams)
from report_stakes import style_time, pct_fmt, RAMP                            # noqa: E402
from caps_bt import Variant, BUDGETS                                           # noqa: E402

REP = os.path.join(ROOT, "reports")
COINS = ["BTC", "ETH", "SOL"]
CAT = ["#257de0", "#f47230", "#00b894", "#f2a600"]          # reference categorical slots 1-4 (validated in order)
NOTE = ("Live rules: R3c (edge ≥ 1c) in Stressed + E14 (edge ≥ 1c, ≤ 14 days left) in Trending. All coins = three \\$3,333 "
        "accounts, one per coin; stakes and caps are % of that coin's account (3% = \\$100 at the start). No leverage. "
        "Bid = mid − 1c, fee 0.01·p·(1−p). Polymarket monthly ladders at 12:00 UTC, 21 Nov 2024 – 1 Dec 2026 (derived).")
V = lambda **k: Variant(**k).id
UNCAPPED3, PICK3, PLAN = V(size="3%"), V(size="3%", market_cap=0.10), V(size="1%")
LINES = [(PICK3, "3% + no market above 10%", CAT[0], 2.4), (UNCAPPED3, "3% uncapped", CAT[1], 1.6),
         (V(size="3%", dir_cap=0.25), "3% + 25% cap per coin and direction", CAT[2], 1.6),
         (V(size="3%", entry="first only"), "3% one entry per market", CAT[3], 1.6)]
SINGLE_ROWS = [("uncapped", {}), ("edge step entry", dict(entry="edge step")), ("first entry only", dict(entry="first only")),
               ("market ≤ 10%", dict(market_cap=0.10)), ("coin-direction ≤ 25%", dict(dir_cap=0.25)),
               ("coin-direction ≤ 10%", dict(dir_cap=0.10)), ("book ≤ 50%", dict(book_cap=0.50)), ("book ≤ 30%", dict(book_cap=0.30))]


def load():
    cv = pd.read_csv(os.path.join(REP, "caps_equity_daily.csv.gz"), parse_dates=["date"])
    T = {n: pd.read_csv(os.path.join(REP, f"{n}.csv")) for n in
         ("caps_summary", "caps_variants", "caps_decision", "caps_neighbours", "caps_singles", "caps_blocked_3pct")}
    T["caps_variants"]["coins_near_ruin"] = T["caps_variants"].coins_near_ruin.fillna("")
    return cv, T


def curve(cv, vid, coin="All coins"):
    return cv[(cv.variant == vid) & (cv.coin == coin)].sort_values("date")


def label_ends(ax, x_end, ends, span):
    ends.sort(key=lambda e: e[0]); prev = -1e18
    for v, txt, col in ends:
        y = max(v, prev + span * 0.06); prev = y
        ax.annotate(f"{txt}  ${v:,.0f}", (x_end + pd.Timedelta(days=8), y), color=INK, fontsize=7.5, va="center", annotation_clip=False)
        ax.plot([x_end + pd.Timedelta(days=1)], [v], marker="o", ms=4, color=col, clip_on=False)


def fig_3pct(cv, vt):
    fig, (a, b) = plt.subplots(2, 1, figsize=(10.5, 6.8), sharex=True, gridspec_kw=dict(height_ratios=[1.6, 1]))
    g = curve(cv, PLAN)
    a.plot(g.date, g.value, color=GRAY, lw=1.4, ls=(0, (4, 2)), label="1% uncapped (the plan's pick)")
    b.plot(g.date, (g.value / g.value.cummax() - 1) * 100, color=GRAY, lw=1.2, ls=(0, (4, 2)))
    ends = [(g.value.iloc[-1], f"1% uncapped (Sharpe {vt.set_index('variant').loc[PLAN].sharpe:.2f})", GRAY)]
    for vid, lab, col, lw in reversed(LINES):
        g = curve(cv, vid)
        a.plot(g.date, g.value, color=col, lw=lw, label=lab, zorder=3 if vid == PICK3 else 2)
        b.plot(g.date, (g.value / g.value.cummax() - 1) * 100, color=col, lw=lw * 0.8, zorder=3 if vid == PICK3 else 2)
        r = vt.set_index("variant").loc[vid]
        ends.append((g.value.iloc[-1], f"{lab.split(' + ')[-1] if ' + ' in lab else lab} (Sharpe {r.sharpe:.2f})", col))
    a.axhline(10000, color=INK2, lw=0.8); a.yaxis.set_major_formatter(usd); a.set_ylim(7000, 25000)
    label_ends(a, cv.date.max(), ends, 18000)
    h, l = a.get_legend_handles_labels(); a.legend(h[::-1], l[::-1], loc="upper left", fontsize=7.5, frameon=False)
    a.set_ylabel("Account value")
    for L in BUDGETS: b.axhline(-L, color=INK2, lw=0.7, ls=(0, (4, 3)))
    b.text(cv.date.min(), -15 + 0.8, "15% budget", fontsize=7, color=INK2); b.text(cv.date.min(), -25 + 0.8, "25% budget", fontsize=7, color=INK2)
    b.yaxis.set_major_formatter(pct_fmt); b.set_ylim(-30, 1); b.set_ylabel("Below previous peak")
    style_time(b)
    fig.suptitle("$10,000 across BTC, ETH and SOL at 3% per daily signal: uncapped vs capped (derived)", x=0.01, ha="left", fontsize=10.5)
    fig.text(0.01, 0.005, NOTE, fontsize=6.5, color=INK2, wrap=True)
    fig.tight_layout(rect=(0, 0.035, 0.80, 0.965))
    fig.savefig(os.path.join(REP, "fig_caps_3pct.png")); plt.close(fig)


def fig_sharpe(vt):
    fig, ax = plt.subplots(figsize=(9, 4.2))
    idx = vt.set_index("variant")
    ys = np.arange(len(SINGLE_ROWS))[::-1]
    for size, dy in (("3%", 0.0), ("5%", 0.0), ("7%", 0.0)):
        xs = [idx.loc[Variant(size=size, **kw).id, "sharpe"] for _, kw in SINGLE_ROWS]
        ruin = [bool(idx.loc[Variant(size=size, **kw).id, "near_ruin"]) or idx.loc[Variant(size=size, **kw).id, "coins_near_ruin"] != ""
                for _, kw in SINGLE_ROWS]
        col = RAMP[int(size[:-1])]
        for x, y, rr in zip(xs, ys, ruin):
            ax.plot(x, y + dy, marker="o", ms=8, mfc="white" if rr else col, mec=col, mew=1.8, ls="none", zorder=3)
        ax.plot([], [], marker="o", ms=7, color=col, ls="none", label=f"{size} per signal")
    ax.plot([], [], marker="o", ms=7, mfc="white", mec=INK2, ls="none", label="a coin account near ruin")
    for (lab, kw), y in zip(SINGLE_ROWS, ys):
        x3 = idx.loc[Variant(size="3%", **kw).id, "sharpe"]
        ax.annotate(f"{x3:.2f}", (x3, y), xytext=(0, 8), textcoords="offset points", ha="center", fontsize=7, color=INK)
    ax.axvline(idx.loc[PLAN, "sharpe"], color=GRAY, lw=0.9, ls=(0, (4, 2)))
    ax.text(idx.loc[PLAN, "sharpe"], len(SINGLE_ROWS) - 0.45, "1% uncapped", fontsize=7, color=INK2, ha="center")
    ax.set_yticks(ys); ax.set_yticklabels([r[0] for r in SINGLE_ROWS])
    ax.set_xlabel("Sharpe ratio, all-coins account (daily, risk-free rate 0); numbers = 3%")
    ax.set_xlim(-0.05, 1.85); ax.grid(axis="y", alpha=0)
    ax.legend(loc="lower left", fontsize=7.5, frameon=True, framealpha=0.9, edgecolor="none")
    fig.suptitle("Each cap on its own: Sharpe at 3%, 5% and 7% per signal (derived)", x=0.01, ha="left", fontsize=10.5)
    fig.text(0.01, 0.005, NOTE, fontsize=6.3, color=INK2, wrap=True)
    fig.tight_layout(rect=(0, 0.06, 1, 0.95))
    fig.savefig(os.path.join(REP, "fig_caps_sharpe.png")); plt.close(fig)


def fig_frontier(vt):
    fig, ax = plt.subplots(figsize=(10.5, 5))
    for size in ("1%", "3%", "5%", "7%", "Kelly/4"):
        x = vt[vt["size"] == size]
        bad = x.near_ruin | (x.coins_near_ruin != "")
        col = RAMP[int(size[:-1])] if size != "Kelly/4" else CAT[1]
        ax.scatter(-x.max_drawdown_pct[~bad], x.ann_return_pct[~bad], s=22, color=col, edgecolor="white", lw=0.6,
                   label=f"{size} per signal" if size != "Kelly/4" else "quarter Kelly", zorder=3)
        ax.scatter(-x.max_drawdown_pct[bad], x.ann_return_pct[bad], s=22, facecolor="white", edgecolor=col, lw=1.0, zorder=2)
    ax.scatter([], [], s=22, facecolor="white", edgecolor=INK2, label="a coin account near ruin")
    for L in BUDGETS:
        ax.axvline(L, color=INK2, lw=0.8, ls=(0, (4, 3)))
        ax.text(L + 0.3, -8, f"{L}% budget", fontsize=7, color=INK2)
    idx = vt.set_index("variant")
    for vid, lab, tx, ty in ((PLAN, "1% uncapped (plan's pick)", 0.8, 26), (UNCAPPED3, "3% uncapped", 23, 51),
                             (PICK3, "3% + market ≤ 10%", 3, 45), (V(size="7%"), "7% uncapped", 36, 64)):
        r = idx.loc[vid]
        ax.annotate(lab, (-r.max_drawdown_pct, r.ann_return_pct), xytext=(tx, ty), fontsize=7.5, color=INK,
                    arrowprops=dict(arrowstyle="-", color=INK2, lw=0.6, shrinkA=2, shrinkB=4))
    ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _: f"−{v:.0f}%")); ax.yaxis.set_major_formatter(pct_fmt)
    ax.set_xlabel("Worst drawdown, all-coins account"); ax.set_ylabel("Annual return")
    ax.set_xlim(0, 45); ax.set_ylim(-10, 70)
    ax.legend(loc="upper left", fontsize=7.5, frameon=False, bbox_to_anchor=(1.01, 1.0))
    fig.suptitle("All 270 variants: return against worst drawdown (in-sample; derived)", x=0.01, ha="left", fontsize=10.5)
    fig.text(0.01, 0.005, NOTE, fontsize=6.3, color=INK2, wrap=True)
    fig.tight_layout(rect=(0, 0.05, 0.84, 0.95))
    fig.savefig(os.path.join(REP, "fig_caps_frontier.png")); plt.close(fig)


def fig_by_coin(cv, summ):
    fig, axes = plt.subplots(1, 3, figsize=(12, 3.8), sharey=True)
    s = summ.set_index(["variant", "coin"])
    for ax, coin in zip(axes, COINS):
        ends = []
        for vid, lab, col, lw in (LINES[1], LINES[0]):
            g = curve(cv, vid, coin)
            ax.plot(g.date, g.value, color=col, lw=lw, label=lab)
            r = s.loc[(vid, coin)]
            ends.append((g.value.iloc[-1], f"DD {r.max_drawdown_pct:.0f}%", col))
        ax.axhline(10000, color=INK2, lw=0.8); ax.yaxis.set_major_formatter(usd); ax.set_ylim(0, 35000)
        label_ends(ax, cv.date.max(), ends, 35000)
        style_time(ax); ax.xaxis.set_major_locator(mdates.MonthLocator(bymonth=(1, 7)))
        ax.set_title(f"{coin}, $10,000", loc="left", fontsize=9.5)
    axes[0].legend(loc="upper left", fontsize=7.5, frameon=False)
    fig.suptitle("One $10,000 account per coin at 3% per signal: uncapped vs no market above 10% (derived)", x=0.01, ha="left", fontsize=10.5)
    fig.text(0.01, 0.005, NOTE, fontsize=6.3, color=INK2, wrap=True)
    fig.tight_layout(rect=(0, 0.07, 0.95, 0.94))
    fig.savefig(os.path.join(REP, "fig_caps_by_coin.png")); plt.close(fig)


# ---------------------------------------------------------------- tables
def stats_cols(x, label):
    return pd.DataFrame({
        label: x[label], "final": x.final_usd.map(lambda v: f"${v:,.0f}"),
        "annual return": x.ann_return_pct.map(lambda v: f"{v:+.1f}%"), "volatility": x.ann_vol_pct.map(lambda v: f"{v:.1f}%"),
        "Sharpe": x.sharpe.map(lambda v: f"{v:.2f}"), "max drawdown": x.max_drawdown_pct.map(lambda v: f"{v:.1f}%"),
        "worst month": [f"{m}, {v:.1f}%" for m, v in zip(x.worst_month, x.worst_month_pct)],
        "avg deployed": x.mean_deployed_pct.map(lambda v: f"{v:.1f}%"),
        "worst coin drawdown": x.worst_coin_dd_pct.map(lambda v: f"{v:.1f}%"),
        "coins near ruin": x.coins_near_ruin.map(lambda v: f"**{v}**" if v else "none"),
        "halves (annual)": [f"{a:+.0f}% / {b:+.0f}%" for a, b in zip(x.half1_ann_pct, x.half2_ann_pct)]})


def write_tables(T):
    vt = T["caps_variants"].copy()
    parts = ["# Risk caps on the live rules: all tables (generated by model/report_caps.py)", "",
             "Derived. All-coins account = three $3,333 accounts, one per coin; stakes and caps are % of that coin's "
             "account. Sharpe from daily changes in the marked value, risk-free rate 0. Halves: Dec 2024 – Nov 2025 / "
             "Dec 2025 – Nov 2026.", ""]
    idx = vt.set_index("variant")
    for size in ("3%", "5%", "7%"):
        rows = []
        for lab, kw in SINGLE_ROWS:
            r = idx.loc[Variant(size=size, **kw).id].copy(); r["setting"] = lab; rows.append(r)
        x = pd.DataFrame(rows)
        parts += [f"## {size} per signal: each cap on its own", "", md(stats_cols(x, "setting")), ""]
    parts += ["## Decision rule picks", "", md(T["caps_decision"].round(3)), "",
              "## Neighbours of the picks (one setting moved one level)", "", md(T["caps_neighbours"].round(3)), "",
              "## Where the cuts fell at 3% (P&L per $1 staked on what was placed vs what the caps or cash cut)", "",
              md(T["caps_blocked_3pct"].round(2)), ""]
    for size in ("1%", "3%", "5%", "7%", "Kelly/4"):
        x = vt[vt["size"] == size].sort_values("sharpe", ascending=False).head(10)
        parts += [f"## Top 10 by Sharpe at {size}", "", md(stats_cols(x, "variant")), ""]
    s = T["caps_summary"]
    pc = s[s.variant.isin([PLAN, UNCAPPED3, PICK3]) & (s.coin != "All coins")]
    pc = pc[["variant", "coin", "final_usd", "ann_return_pct", "sharpe", "max_drawdown_pct", "max_drawdown_at_cost_pct",
             "worst_month", "worst_month_pct", "peak_one_market_pct", "worst_cluster_pct", "near_ruin"]]
    parts += ["## Per coin ($10,000 each): plan's pick, 3% uncapped, 3% + market cap", "", md(pc.round(2)), ""]
    open(os.path.join(REP, "caps_tables.md"), "w").write("\n".join(parts))


def main():
    cv, T = load()
    fig_3pct(cv, T["caps_variants"])
    fig_sharpe(T["caps_variants"])
    fig_frontier(T["caps_variants"])
    fig_by_coin(cv, T["caps_summary"])
    write_tables(T)
    print("wrote reports/fig_caps_*.png and reports/caps_tables.md")


if __name__ == "__main__":
    main()

"""
report_sd.py - charts and generated tables for reports/stress_defs.md, from the reports/sd_*.csv outputs of
model/stress_defs_bt.py.

Writes reports/fig_sd_overlap.png (how often one signal fires when another does), reports/fig_sd_variants.png
(all-coins Sharpe and pooled P&L per trade by definition), reports/fig_sd_equity.png and fig_sd_equity_by_coin.png
($10,000 accounts) and reports/stress_defs_tables.md.
Usage: python3 model/report_sd.py
"""
import os, sys
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap

HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE); sys.path.insert(0, ROOT)
from report_v2 import md                                                       # noqa: E402
from report_vf import SLOT, GRAY, INK, INK2, usd, COINS, REP                   # noqa: E402  (same palette and style)
import report_vf                                                               # noqa: E402,F401  (applies rcParams)
import matplotlib.dates as mdates                                              # noqa: E402

ORDER = ["CUR", "H", "R", "T", "V", "M", "CUR&T", "CUR&V", "CUR|T", "CUR|V", "VOTE2", "MKT2", "MKT1", "ALL"]
SHORT = {"CUR": "Today's rule: H or R", "H": "H  HAR > implied", "R": "R  RV7/RV30 > 1.3", "T": "T  inverted term structure",
         "V": "V  implied high in 90-day range", "M": "M  large move in 7 days", "CUR&T": "Today's rule and T",
         "CUR&V": "Today's rule and V", "CUR|T": "Today's rule or T", "CUR|V": "Today's rule or V",
         "VOTE2": "2 of H, T, V, M", "MKT2": "2 of T, V, M (no HAR)", "MKT1": "Any of T, V, M (no HAR)",
         "ALL": "No regime filter"}
SIGS = ["H", "R", "T", "V", "M", "S"]
SIG_SHORT = {"H": "H  HAR > implied", "R": "R  RV7/RV30 > 1.3", "T": "T  inverted term str.", "V": "V  implied high",
             "M": "M  large move", "S": "Today's Stressed"}
DRAW = ["CUR", "VOTE2", "MKT2"]            # coloured lines on the equity charts (slots 1-3); ALL in gray
BLUES = LinearSegmentedColormap.from_list("seq", ["#f3f7fc", "#a9cbf2", "#257de0", "#123f73"])


def load():
    names = ["sd_by_variant", "sd_halves", "sd_good_only", "sd_by_direction", "sd_by_side", "sd_sensitivity",
             "sd_equity_summary", "sd_bootstrap", "sd_decision", "sd_overlap_pairs", "sd_overlap_summary", "sd_overlap_spearman"]
    T = {n: pd.read_csv(os.path.join(REP, f"{n}.csv")) for n in names}
    cv = pd.read_csv(os.path.join(REP, "sd_equity_daily.csv.gz"), parse_dates=["date"])
    return T, cv


def fig_overlap(p):
    x = p[(p["sample"] == "all days") & (p.coin == "All coins")]
    M = x.pivot(index="a", columns="b", values="p_b_given_a_pct").reindex(index=SIGS, columns=SIGS)
    fig, ax = plt.subplots(figsize=(6.6, 4.6))
    ax.imshow(M.to_numpy(), cmap=BLUES, vmin=0, vmax=100)
    for i in range(len(SIGS)):
        for j in range(len(SIGS)):
            v = M.iat[i, j]
            ax.text(j, i, f"{v:.0f}%", ha="center", va="center", fontsize=8, color="white" if v >= 60 else INK)
    ax.set_xticks(range(len(SIGS))); ax.set_xticklabels([SIG_SHORT[s] for s in SIGS], rotation=30, ha="right", fontsize=8)
    ax.set_yticks(range(len(SIGS))); ax.set_yticklabels([SIG_SHORT[s] for s in SIGS], fontsize=8)
    ax.grid(False)
    for s in ax.spines.values(): s.set_visible(False)
    ax.set_xlabel("... this signal also fires (share of the row signal's days)")
    ax.set_ylabel("When this signal fires ...")
    ax.set_title("Signal overlap (derived)\nBTC + ETH + SOL, 2,206 coin-days, 21 Nov 2024 – 17 Dec 2026", loc="left", fontsize=9.5)
    fig.tight_layout(); fig.savefig(os.path.join(REP, "fig_sd_overlap.png")); plt.close(fig)


def fig_variants(T):
    e = T["sd_equity_summary"]; e = e[(e.coin == "All coins")].set_index("variant").reindex(ORDER)
    b = T["sd_bootstrap"].set_index("variant")
    v = T["sd_by_variant"]; v = v[(v.kind == "monthly") & (v.half_spread_c == 1.0) & (v.coin == "All coins")].set_index("variant").reindex(ORDER)
    y = np.arange(len(ORDER))[::-1]
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(11, 4.6), sharey=True)
    cur = e.loc["CUR", "sharpe"]
    lo = np.array([cur + b.loc[k, "diff_p05"] if k in b.index else np.nan for k in ORDER])
    hi = np.array([cur + b.loc[k, "diff_p95"] if k in b.index else np.nan for k in ORDER])
    a1.hlines(y, lo, hi, color=GRAY, lw=2.5, alpha=0.45)
    cols = [SLOT[0] if k == "CUR" else INK2 for k in ORDER]
    a1.scatter(e.sharpe, y, s=46, c=cols, edgecolors="white", linewidths=0.8, zorder=3)
    a1.axvline(cur, color=SLOT[0], lw=1, ls=(0, (3, 2)))
    a1.set_xlabel("Sharpe of the all-coins $10,000 account (daily, rf 0)")
    a1.set_title("Risk-adjusted: gray bar = 5–95% bootstrap range vs today's rule", loc="left", fontsize=9)
    se = v.se_c.fillna(0).to_numpy()
    a2.errorbar(v.pnl_c, y, xerr=1.96 * se, fmt="none", ecolor=GRAY, elinewidth=2.5, alpha=0.45)
    a2.scatter(v.pnl_c, y, s=46, c=cols, edgecolors="white", linewidths=0.8, zorder=3)
    a2.axvline(0, color=INK2, lw=0.8)
    for k, yy in zip(ORDER, y):
        a2.annotate(f"{int(v.loc[k, 'trades'])}", (v.pnl_c.max() + 1.96 * np.nanmax(se) + 0.4, yy), fontsize=7, color=INK2,
                    va="center", annotation_clip=False)
    a2.set_xlabel("P&L per trade, c per $1 (±1.96 se, clustered by month); right: trades")
    a2.set_title("Per trade, all coins pooled", loc="left", fontsize=9)
    a1.set_yticks(y); a1.set_yticklabels([SHORT[k] for k in ORDER], fontsize=8)
    for a in (a1, a2): a.grid(axis="y", alpha=0)
    fig.suptitle("Stressed definitions with the R3c selling rule (bid − fee − smile fair ≥ 1c), monthly ladders (derived)",
                 x=0.01, ha="left", fontsize=10)
    fig.tight_layout(rect=(0, 0, 0.97, 1)); fig.savefig(os.path.join(REP, "fig_sd_variants.png")); plt.close(fig)


def draw_lines(ax, cv, coin, label_ends=True):
    g0 = cv[(cv.coin == coin) & (cv.variant == "ALL")].sort_values("date")
    ax.plot(g0.date, g0.value, color=GRAY, lw=1.4, ls=(0, (4, 2)), label=SHORT["ALL"])
    ends = [(g0.value.iloc[-1], "No filter", GRAY)]
    for vid, col in zip(DRAW, SLOT):
        g = cv[(cv.coin == coin) & (cv.variant == vid)].sort_values("date")
        ax.plot(g.date, g.value, color=col, lw=2, label=SHORT[vid])
        ends.append((g.value.iloc[-1], SHORT[vid].split(":")[0] if vid == "CUR" else vid, col))
    ax.axhline(10000, color=INK2, lw=0.8)
    if label_ends:
        ends.sort(key=lambda e: e[0]); lo, hi = ax.get_ylim(); gap = (hi - lo) * 0.05; prev = -1e18
        x = cv.date.max() + pd.Timedelta(days=6)
        for v, txt, col in ends:
            yv = max(v, prev + gap); prev = yv
            ax.annotate(f"{txt}  ${v:,.0f}", (x, yv), color=INK, fontsize=7.5, va="center", annotation_clip=False)
            ax.plot([cv.date.max() + pd.Timedelta(days=1)], [v], marker="o", ms=4, color=col, clip_on=False)
    ax.yaxis.set_major_formatter(usd)
    ax.xaxis.set_major_locator(mdates.MonthLocator(bymonth=(1, 4, 7, 10)))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %y"))


def fig_equity(cv):
    fig, ax = plt.subplots(figsize=(9.5, 4.4))
    draw_lines(ax, cv, "All coins")
    ax.set_title("$10,000 split across BTC, ETH and SOL monthly ladders, R3c rule, by Stressed definition (derived)", loc="left", fontsize=10)
    ax.set_ylabel("account value, marked at Polymarket mid")
    ax.legend(frameon=False, fontsize=7.5, loc="upper left")
    fig.text(0.01, 0.01, "Sizing (assumption): each signal buys NO with 1% of the account; no leverage. Bid = mid − 1c, fee 0.01·p·(1−p). "
             "Polymarket prices at 12:00 UTC, Nov 2024 – Nov 2026.", fontsize=7, color=INK2)
    fig.tight_layout(rect=(0, 0.04, 0.86, 1)); fig.savefig(os.path.join(REP, "fig_sd_equity.png")); plt.close(fig)


def fig_equity_by_coin(cv):
    fig, axes = plt.subplots(1, 3, figsize=(12, 3.8), sharey=True)
    for ax, c in zip(axes, COINS):
        draw_lines(ax, cv, c, label_ends=False)
        ax.set_title(f"{c}: $10,000 account", loc="left", fontsize=9.5)
        ax.tick_params(axis="x", labelsize=7)
    axes[0].set_ylabel("account value")
    h, l = axes[0].get_legend_handles_labels()
    fig.legend(h, l, frameon=False, fontsize=7.5, loc="lower center", ncol=4)
    fig.tight_layout(rect=(0, 0.08, 1, 1)); fig.savefig(os.path.join(REP, "fig_sd_equity_by_coin.png")); plt.close(fig)


def pivot(t, cols, val="pnl_c", idx="variant"):
    p = t.pivot_table(index=idx, columns=cols, values=val, sort=False).round(2)
    if isinstance(p.columns, pd.MultiIndex): p.columns = [" ".join(map(str, c)) for c in p.columns]
    return p.reset_index()


def tables(T):
    mono = lambda t: t[(t.kind == "monthly") & (t.half_spread_c == 1.0)]
    out = ["# Stressed definitions: generated tables", "",
           "Generated by `model/report_sd.py` from `reports/sd_*.csv`. Every variant trades the R3c rule (bid − fee − smile "
           "fair ≥ 1c) on coin-days with every signal defined. Monthly ladders, bid = mid − 1c unless stated. P&L in cents "
           "per $1 payout per trade, standard errors clustered by event (pooled coins: by settlement month). Derived figures.", ""]
    v = T["sd_by_variant"]
    for hs in (1.0, 0.5):
        m = v[(v.kind == "monthly") & (v.half_spread_c == hs)]
        for c in COINS + ["All coins"]:
            x = m[m.coin == c][["variant", "label", "trades", "share_of_r3c_pct", "clusters", "pnl_c", "se_c", "t_stat", "ess",
                                "hit_pct", "edge_c", "mid_c", "worst_cluster", "worst_cluster_pnl_c"]]
            out += [f"## {c}, monthly, bid = mid − {hs:g}c", "", md(x), ""]
    out += ["## Decision rule (plan: reports/stress_defs_spec.md)", "", md(T["sd_decision"]), ""]
    out += ["## Bootstrap of the all-coins Sharpe difference vs today's rule (information only)", "",
            "Paired circular block bootstrap of daily account returns, 30-day blocks, 2,000 resamples.", "", md(T["sd_bootstrap"]), ""]
    e = T["sd_equity_summary"]
    for c in ["All coins"] + COINS:
        x = e[e.coin == c][["variant", "final_usd", "return_pct", "ann_return_pct", "ann_vol_pct", "sharpe", "sharpe_h1", "sharpe_h2",
                            "max_drawdown_pct", "worst_month", "worst_month_pct", "up_months", "down_months",
                            "mean_month_ret_up_pct", "mean_month_ret_down_pct", "mean_deployed_pct", "entries", "days_capped"]]
        out += [f"## $10,000 account: {c}", "",
                "Annual return compounds the final value over 2.03 years (21 Nov 2024 to 2 Dec 2026). Volatility and Sharpe "
                "(risk-free 0) use daily changes in the marked account value. sharpe_h1 / h2: days before / from 1 Dec 2025. "
                "Up / down month: the coin's 08:00 UTC price on the 1st of the next month vs the 1st of the month (all coins: "
                "at least two of three). Rows below the line of 14 definitions are the sensitivity variants.", "", md(x), ""]
    out += ["## Sample halves (events settling Dec 2024–Nov 2025 vs Dec 2025–Nov 2026): P&L c per $1", "",
            md(pivot(mono(T["sd_halves"]), ["coin", "half"])), ""]
    out += ["## Up vs down months (event direction, as in PR #2): P&L c per $1", "",
            md(pivot(mono(T["sd_by_direction"]), ["coin", "month_dir"])), "",
            "Trades:", "", md(pivot(mono(T["sd_by_direction"]), ["coin", "month_dir"], "trades")), ""]
    out += ["## Good-smile days only: P&L c per $1", "", md(pivot(mono(T["sd_good_only"]), ["coin"])), ""]
    out += ["## By side: P&L c per $1", "", md(pivot(mono(T["sd_by_side"]), ["coin", "side"])), ""]
    s = mono(T["sd_sensitivity"])
    out += ["## Sensitivity: other signal parameters (not used for the decision)", "",
            md(s[["coin", "variant", "label", "trades", "pnl_c", "se_c", "t_stat"]]), ""]
    yb = v[(v.kind != "monthly") & (v.half_spread_c == 1.0) & (v.coin == "All coins")]
    out += ["## Yearly and by-date ladders (one completed event per coin: anecdotal)", "",
            md(pivot(yb, ["kind"], "pnl_c")), "", md(pivot(yb, ["kind"], "trades")), ""]
    os_ = T["sd_overlap_summary"]
    out += ["## Overlap: per signal", "", md(os_.drop(columns=["label"])), ""]
    p = T["sd_overlap_pairs"]
    for smp in ("all days", "R3c candidate days"):
        for c in COINS + ["All coins"]:
            x = p[(p["sample"] == smp) & (p.coin == c)]
            out += [f"## Overlap, {smp}, {c}: phi correlation", "", md(x.pivot(index="a", columns="b", values="phi").reset_index()), "",
                    f"P(column fires | row fires), %:", "", md(x.pivot(index="a", columns="b", values="p_b_given_a_pct").reset_index(), 0), ""]
    sp = T["sd_overlap_spearman"]
    out += ["## Spearman correlation of the underlying scores (higher = more stressed)", "",
            md(pivot(sp, ["b"], "spearman", ["coin", "a"])), ""]
    open(os.path.join(REP, "stress_defs_tables.md"), "w").write("\n".join(out))


def main():
    T, cv = load()
    fig_overlap(T["sd_overlap_pairs"]); fig_variants(T); fig_equity(cv); fig_equity_by_coin(cv); tables(T)


if __name__ == "__main__":
    main()

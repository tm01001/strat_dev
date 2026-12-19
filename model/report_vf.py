"""
report_vf.py - charts and generated tables for reports/view_free_rules.md, from the reports/vf_*.csv outputs of
model/viewfree_bt.py.

Writes reports/fig_vf_equity.png (the $10,000 all-coins account), reports/fig_vf_equity_by_coin.png (one $10,000
account per coin), reports/fig_vf_pnl_by_rule.png (mean P&L per trade by rule) and reports/view_free_rules_tables.md.
Usage: python3 model/report_vf.py [--highlight R3c:stressed]      # the variant to draw beside the baseline
"""
import argparse, os, sys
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

REP = os.path.join(ROOT, "reports")
COINS = ["BTC", "ETH", "SOL"]
# categorical slots 1-3 of the reference palette (validated all-pairs on white); reference series in neutral gray
SLOT = ["#257de0", "#f47230", "#00b894"]
GRAY, INK, INK2 = "#8c8c8c", "#191919", "#666666"
plt.rcParams.update({"figure.dpi": 110, "savefig.dpi": 200, "axes.spines.top": False, "axes.spines.right": False,
                     "axes.grid": True, "grid.alpha": 0.25, "grid.linewidth": 0.6, "font.size": 9,
                     "axes.edgecolor": INK2, "axes.labelcolor": INK, "xtick.color": INK2, "ytick.color": INK2,
                     "text.color": INK})
RULE_ORDER = ["R0", "R1", "R2", "R3a", "R3b", "R3c", "R3d", "R4a", "R4b", "R4c", "R5"]
SHORT = {"R0": "R0 sell everything", "R1": "R1 market hurdle", "R2": "R2 ask-smile hurdle", "R3a": "R3a edge ≥ 0.25c",
         "R3b": "R3b edge ≥ 0.5c", "R3c": "R3c edge ≥ 1c", "R3d": "R3d edge ≥ 2c", "R4a": "R4a edge ≥ 10% of fair",
         "R4b": "R4b edge ≥ 25% of fair", "R4c": "R4c edge ≥ 50% of fair", "R5": "R5 market hurdle net of wick"}
FLT = {"all": "all regimes", "stressed": "Stressed only"}
usd = FuncFormatter(lambda v, _: f"${v:,.0f}")


def variant_name(rid, f):
    return f"{SHORT[rid]}, {FLT[f]}"


def load():
    cv = pd.read_csv(os.path.join(REP, "vf_equity_daily.csv.gz"), parse_dates=["date"])
    return cv, {n: pd.read_csv(os.path.join(REP, f"{n}.csv")) for n in
                ("vf_by_rule", "vf_by_regime", "vf_halves", "vf_good_only", "vf_by_side", "vf_by_direction", "vf_decision",
                 "vf_equity_summary")}


def chosen_variants(highlight):
    """Baseline (R1, all regimes), R1 in Stressed only, and the highlighted variant (default: the plan's pick)."""
    v = [("R1", "all"), ("R1", "stressed")]
    return v + [highlight] if highlight not in v else v + [("R2", "all")]


def draw_lines(ax, cv, coin, variants, label_ends=True):
    g0 = cv[(cv.coin == coin) & (cv.rule == "R0") & (cv.regime_filter == "all")].sort_values("date")
    ax.plot(g0.date, g0.value, color=GRAY, lw=1.4, ls=(0, (4, 2)), label=variant_name("R0", "all"))
    ends = [(g0.value.iloc[-1], "R0 everything", GRAY)]
    for (rid, f), col in zip(variants, SLOT):
        g = cv[(cv.coin == coin) & (cv.rule == rid) & (cv.regime_filter == f)].sort_values("date")
        ax.plot(g.date, g.value, color=col, lw=2, label=variant_name(rid, f))
        ends.append((g.value.iloc[-1], f"{rid}{' Stressed' if f == 'stressed' else ''}", col))
    ax.axhline(10000, color=INK2, lw=0.8)
    if label_ends:                                  # direct end labels in text ink, nudged apart
        ends.sort(key=lambda e: e[0]); lo, hi = ax.get_ylim(); gap = (hi - lo) * 0.045; prev = -1e18
        x = cv.date.max() + pd.Timedelta(days=6)
        for v, txt, col in ends:
            y = max(v, prev + gap); prev = y
            ax.annotate(f"{txt}  ${v:,.0f}", (x, y), color=INK, fontsize=7.5, va="center", annotation_clip=False)
            ax.plot([cv.date.max() + pd.Timedelta(days=1)], [v], marker="o", ms=4, color=col, clip_on=False)
    ax.yaxis.set_major_formatter(usd)
    ax.xaxis.set_major_locator(mdates.MonthLocator(bymonth=(1, 4, 7, 10)))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %y"))


def fig_equity(cv, variants):
    fig, ax = plt.subplots(figsize=(9.5, 4.4))
    draw_lines(ax, cv, "All coins", variants)
    ax.set_title("$10,000 split equally across BTC, ETH and SOL monthly ladders: account value (derived)", loc="left", fontsize=10)
    ax.set_ylabel("account value, marked at Polymarket mid")
    ax.legend(frameon=False, fontsize=7.5, loc="upper left")
    fig.text(0.01, 0.01, "Sizing (assumption): each signal buys NO with 1% of the account; no leverage. Bid = mid − 1c, fee 0.01·p·(1−p). "
             "Polymarket prices at 12:00 UTC, Nov 2024 – Nov 2026.", fontsize=7, color=INK2)
    fig.tight_layout(rect=(0, 0.04, 0.86, 1)); fig.savefig(os.path.join(REP, "fig_vf_equity.png")); plt.close(fig)


def fig_equity_by_coin(cv, variants):
    fig, axes = plt.subplots(1, 3, figsize=(12, 3.8), sharey=True)
    for ax, c in zip(axes, COINS):
        draw_lines(ax, cv, c, variants, label_ends=False)
        ax.set_title(f"{c}: $10,000 account", loc="left", fontsize=9.5)
        ax.tick_params(axis="x", labelrotation=0, labelsize=7)
    axes[0].set_ylabel("account value")
    h, l = axes[0].get_legend_handles_labels()
    fig.legend(h, l, frameon=False, fontsize=7.5, loc="lower center", ncol=4)
    fig.tight_layout(rect=(0, 0.08, 1, 1)); fig.savefig(os.path.join(REP, "fig_vf_equity_by_coin.png")); plt.close(fig)


def fig_pnl_by_rule(by_rule):
    t = by_rule[(by_rule.kind == "monthly") & (by_rule.half_spread_c == 1.0)]
    fig, axes = plt.subplots(1, 4, figsize=(12.5, 4.2), sharey=True)
    ypos = {r: i for i, r in enumerate(RULE_ORDER[::-1])}
    for ax, c in zip(axes, COINS + ["All coins"]):
        for k, (f, col) in enumerate((("all", SLOT[0]), ("stressed", SLOT[1]))):
            d = t[(t.coin == c) & (t.regime_filter == f)].set_index("rule").reindex(RULE_ORDER)
            y = np.array([ypos[r] for r in d.index]) + (0.17 if k == 0 else -0.17)
            se = d.se_c.fillna(0).to_numpy()
            ax.errorbar(d.pnl_c, y, xerr=1.96 * se, fmt="o", ms=5, color=col, ecolor=col, elinewidth=1.2, capsize=0,
                        label=FLT[f], markeredgecolor="white", markeredgewidth=0.8)
        ax.axvline(0, color=INK2, lw=0.8)
        ax.set_title("All coins pooled" if c == "All coins" else c, loc="left", fontsize=9.5)
        ax.set_xlabel("P&L per trade, c per $1 (±1.96 se)")
        ax.grid(axis="y", alpha=0)
    axes[0].set_yticks(list(ypos.values())); axes[0].set_yticklabels([SHORT[r] for r in ypos], fontsize=8)
    h, l = axes[0].get_legend_handles_labels()
    fig.legend(h, l, frameon=False, fontsize=8, loc="upper right", ncol=2)
    fig.suptitle("Selling YES on Polymarket monthly ladders, by rule (derived; bid = mid − 1c, settled on actual resolutions)",
                 x=0.01, ha="left", fontsize=10)
    fig.tight_layout(); fig.savefig(os.path.join(REP, "fig_vf_pnl_by_rule.png")); plt.close(fig)


def tables(T):
    out = ["# View-free selling rules: generated tables", "",
           "Generated by `model/report_vf.py` from `reports/vf_*.csv`. Monthly ladders, bid = mid − 1c unless stated. "
           "P&L in cents per $1 payout per trade (one market on one day), standard errors clustered by event "
           "(pooled coins: by settlement month). Derived figures; the ask-smile fair value (R2) is an estimate.", ""]
    br = T["vf_by_rule"]
    for hs in (1.0, 0.5):
        m = br[(br.kind == "monthly") & (br.half_spread_c == hs)].copy()
        m["variant"] = [variant_name(r, f) for r, f in zip(m.rule, m.regime_filter)]
        for c in COINS + ["All coins"]:
            x = m[m.coin == c][["variant", "trades", "share_pct", "clusters", "pnl_c", "se_c", "t_stat", "ess", "hit_pct", "edge_c",
                                "worst_cluster", "worst_cluster_pnl_c"]]
            out += [f"## {c}, monthly, bid = mid − {hs:g}c", "", md(x), ""]
    d = T["vf_decision"]
    out += ["## Decision rule (plan: reports/view_free_rules_spec.md)", "", md(d), ""]
    e = T["vf_equity_summary"].copy(); e["variant"] = [variant_name(r, f) for r, f in zip(e.rule, e.regime_filter)]
    for c in ["All coins"] + COINS:
        x = e[e.coin == c][["variant", "final_usd", "return_pct", "ann_return_pct", "ann_vol_pct", "sharpe", "sharpe_monthly",
                            "max_drawdown_pct", "worst_month", "worst_month_pct",
                            "peak_deployed_pct", "mean_deployed_pct", "entries", "days_capped"]]
        out += [f"## $10,000 account: {c}", "",
                "Annualised return compounds the final value over the 2.03 years (21 Nov 2024 to 2 Dec 2026). Volatility and "
                "Sharpe (risk-free rate 0) use daily changes in the marked account value, x sqrt(365) and x 365; "
                "sharpe_monthly uses month-end values.", "", md(x, 2), ""]
    h = T["vf_halves"]; h = h[(h.kind == "monthly") & (h.half_spread_c == 1.0)]
    hp = h.pivot_table(index=["rule", "regime_filter"], columns=["coin", "half"], values="pnl_c", sort=False).round(2)
    hp.columns = [f"{a} {b}" for a, b in hp.columns]; hp = hp.reset_index()
    out += ["## Sample halves: P&L c per $1 by settlement period", "", md(hp), ""]
    g = T["vf_good_only"]; g = g[(g.kind == "monthly") & (g.half_spread_c == 1.0)]
    gp = g.pivot_table(index=["rule", "regime_filter"], columns="coin", values="pnl_c", sort=False).round(2).reset_index()
    out += ["## Good-smile days only: P&L c per $1", "", md(gp), ""]
    r = T["vf_by_regime"]; r = r[(r.kind == "monthly") & (r.half_spread_c == 1.0)]
    rp = r.pivot_table(index=["rule"], columns=["coin", "regime"], values="pnl_c", sort=False).round(2)
    rp.columns = [f"{a} {b}" for a, b in rp.columns]
    out += ["## All-regime rules split by regime: P&L c per $1", "", md(rp.reset_index()), ""]
    s = T["vf_by_side"]; s = s[(s.half_spread_c == 1.0)]
    sp = s.pivot_table(index=["rule", "regime_filter"], columns=["coin", "side"], values="pnl_c", sort=False).round(2)
    sp.columns = [f"{a} {b}" for a, b in sp.columns]
    out += ["## By side (reach / dip): P&L c per $1", "", md(sp.reset_index()), ""]
    dr = T["vf_by_direction"]; dr = dr[(dr.half_spread_c == 1.0)]
    dp = dr.pivot_table(index=["rule", "regime_filter"], columns=["coin", "month_dir"], values="pnl_c", sort=False).round(2)
    dp.columns = [f"{a} {b}" for a, b in dp.columns]
    out += ["## Up months vs down months (diagnostic added after the plan): P&L c per $1", "",
            "A month is up if Binance spot at the event's last panel day (12:00 UTC) is above its first.", "", md(dp.reset_index()), ""]
    open(os.path.join(REP, "view_free_rules_tables.md"), "w").write("\n".join(out))


def main(highlight=("R3c", "stressed")):
    cv, T = load()
    v = chosen_variants(highlight)
    fig_equity(cv, v); fig_equity_by_coin(cv, v); fig_pnl_by_rule(T["vf_by_rule"]); tables(T)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--highlight", default="R3c:stressed", help="variant drawn beside the baseline, e.g. R3c:stressed")
    a = ap.parse_args()
    main(tuple(a.highlight.split(":")))

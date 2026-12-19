"""
report_trend.py - charts and generated tables for reports/trend_rules.md, from reports/trend_*.csv
(model/trend_bt.py, Part A) and reports/trend_hist_*.csv (model/trend_history.py, Part B).

Writes reports/fig_trend_equity.png (all-coins $10,000: trending-only accounts and the live book),
reports/fig_trend_equity_by_coin.png (live book per coin), reports/fig_trend_pnl_by_rule.png (P&L per trade by rule and
trend direction), reports/fig_trend_history.png (Part B) and reports/trend_rules_tables.md.
Usage: python3 model/report_trend.py
"""
import os, sys
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.dates as mdates

HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE); sys.path.insert(0, ROOT)
from report_v2 import md                                                       # noqa: E402
from report_vf import SLOT, GRAY, INK, INK2, usd                               # noqa: E402  (also sets the shared rcParams)
from trend_bt import RULES, REFERENCES                                         # noqa: E402

REP = os.path.join(ROOT, "reports")
COINS = ["BTC", "ETH", "SOL"]
RULE_ORDER = list(RULES)
SHORT = {r: f"{r} {RULES[r][0]}" for r in RULES}
COL = {"T1c": SLOT[0], "C1c": SLOT[1], "E14": SLOT[2]}        # one colour per rule in every chart
NOTE = ("Sizing (assumption): 1% of the account per trade, no leverage. Bid/ask = mid ∓ 1c, fee 0.01·p·(1−p). "
        "Polymarket monthly ladders at 12:00 UTC, Nov 2024 – Nov 2026 (derived).")


def load():
    cv = pd.read_csv(os.path.join(REP, "trend_equity_daily.csv.gz"), parse_dates=["date"])
    T = {n: pd.read_csv(os.path.join(REP, f"{n}.csv")) for n in
         ("trend_by_rule", "trend_halves", "trend_good_only", "trend_by_side", "trend_decision", "trend_equity_summary",
          "trend_hist_splits", "trend_hist_by_year", "trend_hist_calibration", "trend_hist_premise")}
    return cv, T


def end_labels(ax, cv, ends):
    ends.sort(key=lambda e: e[0]); lo, hi = ax.get_ylim(); gap = (hi - lo) * 0.05; prev = -1e18
    x = cv.date.max() + pd.Timedelta(days=6)
    for v, txt, col in ends:
        y = max(v, prev + gap); prev = y
        ax.annotate(f"{txt}  ${v:,.0f}", (x, y), color=INK, fontsize=7.5, va="center", annotation_clip=False)
        ax.plot([cv.date.max() + pd.Timedelta(days=1)], [v], marker="o", ms=4, color=col, clip_on=False)


def series(cv, coin, rule, book):
    return cv[(cv.coin == coin) & (cv.rule == rule) & (cv.book == book)].sort_values("date")


def style_time(ax):
    ax.axhline(10000, color=INK2, lw=0.8)
    ax.yaxis.set_major_formatter(usd)
    ax.xaxis.set_major_locator(mdates.MonthLocator(bymonth=(1, 4, 7, 10)))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %y"))
    ax.tick_params(axis="x", labelsize=7)


def fig_equity(cv, pick):
    fig, axes = plt.subplots(1, 2, figsize=(12.5, 5.2))
    ax = axes[0]; ends = []
    g = series(cv, "All coins", "T0", "trend only")
    ax.plot(g.date, g.value, color=GRAY, lw=1.4, ls=(0, (4, 2)), label=SHORT["T0"]); ends.append((g.value.iloc[-1], "T0", GRAY))
    for r in ("T1c", "C1c", pick):
        g = series(cv, "All coins", r, "trend only")
        ax.plot(g.date, g.value, color=COL.get(r, SLOT[2]), lw=2, label=SHORT[r]); ends.append((g.value.iloc[-1], r, COL.get(r, SLOT[2])))
    style_time(ax); end_labels(ax, cv, ends)
    ax.set_title("Trending days only: the rule trades only in Trending up / down", loc="left", fontsize=9.5)
    ax.set_ylabel("account value, marked at Polymarket mid")
    ax.legend(frameon=False, fontsize=7.5, loc="upper center", bbox_to_anchor=(0.5, -0.09), ncol=2)
    ax = axes[1]; ends = []
    g = series(cv, "All coins", "none", "live book")
    ax.plot(g.date, g.value, color=GRAY, lw=1.6, label="R3c in Stressed alone (live rule)"); ends.append((g.value.iloc[-1], "Stressed rule alone", GRAY))
    for r in ("T1c", "C1c", pick):
        g = series(cv, "All coins", r, "live book")
        ax.plot(g.date, g.value, color=COL.get(r, SLOT[2]), lw=2, label=f"Stressed rule + {r} in trends")
        ends.append((g.value.iloc[-1], f"+ {r}", COL.get(r, SLOT[2])))
    style_time(ax); end_labels(ax, cv, ends)
    ax.set_title("Live book: R3c in Stressed plus the rule in trending regimes", loc="left", fontsize=9.5)
    ax.legend(frameon=False, fontsize=7.5, loc="upper center", bbox_to_anchor=(0.5, -0.09), ncol=2)
    fig.suptitle("$10,000 split equally across BTC, ETH and SOL (derived)", x=0.01, ha="left", fontsize=10.5)
    fig.text(0.01, 0.01, NOTE, fontsize=7, color=INK2)
    fig.tight_layout(rect=(0, 0.04, 0.93, 1)); fig.subplots_adjust(wspace=0.42)
    fig.savefig(os.path.join(REP, "fig_trend_equity.png")); plt.close(fig)


def fig_equity_by_coin(cv, pick):
    fig, axes = plt.subplots(1, 3, figsize=(12, 3.8), sharey=True)
    for ax, c in zip(axes, COINS):
        g = series(cv, c, "none", "live book")
        ax.plot(g.date, g.value, color=GRAY, lw=1.6, label="R3c in Stressed alone (live rule)")
        g = series(cv, c, pick, "live book")
        ax.plot(g.date, g.value, color=COL.get(pick, SLOT[2]), lw=2, label=f"R3c in Stressed + {SHORT[pick]} in trends")
        style_time(ax); ax.set_title(f"{c}: $10,000 account, live book", loc="left", fontsize=9.5)
    axes[0].set_ylabel("account value")
    h, l = axes[0].get_legend_handles_labels()
    fig.legend(h, l, frameon=False, fontsize=7.5, loc="lower center", ncol=2)
    fig.tight_layout(rect=(0, 0.08, 1, 1)); fig.savefig(os.path.join(REP, "fig_trend_equity_by_coin.png")); plt.close(fig)


def dot_panels(axes, frames, titles, rows, labels, colours, xlabel):
    ypos = {r: i for i, r in enumerate(rows[::-1])}
    for ax, d, title in zip(axes, frames, titles):
        d = d.set_index("key").reindex(rows)
        y = np.array([ypos[r] for r in d.index]); se = d.se_c.fillna(0).to_numpy()
        for i, r in enumerate(d.index):
            if pd.isna(d.pnl_c.iloc[i]): continue
            ax.errorbar(d.pnl_c.iloc[i], y[i], xerr=1.96 * se[i], fmt="o", ms=5, color=colours[r], ecolor=colours[r], elinewidth=1.2,
                        capsize=0, markeredgecolor="white", markeredgewidth=0.8)
        ax.axvline(0, color=INK2, lw=0.8); ax.set_title(title, loc="left", fontsize=9.5)
        ax.set_xlabel(xlabel); ax.grid(axis="y", alpha=0)
    axes[0].set_yticks(list(ypos.values())); axes[0].set_yticklabels([labels[r] for r in ypos], fontsize=8)


def fig_pnl_by_rule(by_rule):
    t = by_rule[(by_rule.kind == "monthly") & (by_rule.half_spread_c == 1.0) & (by_rule.coin == "All coins")].assign(key=lambda x: x.rule)
    fig, axes = plt.subplots(1, 3, figsize=(12.5, 4.8), sharey=True)
    colours = {r: (GRAY if r in REFERENCES else SLOT[0]) for r in RULE_ORDER}
    dot_panels(axes, [t[t.direction == d] for d in ("Both trends", "Trending up", "Trending down")],
               ["Both trending regimes", "Trending up days", "Trending down days"], RULE_ORDER, SHORT, colours,
               "P&L per trade, c per $1 (±1.96 se)")
    fig.suptitle("Polymarket monthly ladders on trending days, all coins pooled, by rule (derived; gray = reference rules; "
                 "se clustered by settlement month, none with < 5 months)", x=0.01, ha="left", fontsize=9.5)
    fig.tight_layout(); fig.savefig(os.path.join(REP, "fig_trend_pnl_by_rule.png")); plt.close(fig)


def fig_history(splits):
    s = splits[(splits.coin == "BTC+ETH") & (splits.regime == "Both trends")].assign(key=lambda x: x.subset)
    rows = ["all", "with trend", "against trend", "<= 14 days", "> 14 days", "<= 7 days"]
    labels = {"all": "every touch", "with trend": "with the trend", "against trend": "against the trend",
              "<= 14 days": "14 days or less to go", "> 14 days": "more than 14 days to go", "<= 7 days": "7 days or less to go"}
    colours = {"all": GRAY, "with trend": SLOT[1], "against trend": SLOT[0], "<= 14 days": SLOT[2], "> 14 days": SLOT[2], "<= 7 days": SLOT[2]}
    pers = ["May 2021-Oct 2024 (before smiles)", "Nov 2024-Nov 2026 (Polymarket period)", "May 2021-Nov 2026"]
    fig, axes = plt.subplots(1, 3, figsize=(12.5, 3.6), sharey=True, sharex=True)
    dot_panels(axes, [s[s.period == p] for p in pers], ["May 2021 – Oct 2024", "Nov 2024 – Nov 2026 (Polymarket period)", "Whole span"],
               rows, labels, colours, "P&L per touch sold at fair, c per $1 (±1.96 se)")
    fig.suptitle("Five-year check: BTC and ETH touches sold at flat DVOL fair value on trending days, settled on Binance "
                 "(derived; the price is an estimate)", x=0.01, ha="left", fontsize=9.5)
    fig.tight_layout(); fig.savefig(os.path.join(REP, "fig_trend_history.png")); plt.close(fig)


def tables(T):
    out = ["# Trending-regime rules: generated tables", "",
           "Generated by `model/report_trend.py` from `reports/trend_*.csv`. Part A: Polymarket monthly ladders on Trending up / "
           "Trending down days, bid/ask = mid ∓ 1c unless stated, P&L in cents per $1 payout per trade (one market, one day, one "
           "leg); standard errors clustered by event (pooled coins: by settlement month). Part B: BTC and ETH touches sold at flat "
           "DVOL fair value (estimate), settled on Binance 1-hour highs/lows. All figures derived.", ""]
    cols = ["rule", "label", "trades", "sells", "buys", "months", "pnl_c", "se_c", "t_stat", "ess", "hit_pct", "edge_c", "mid_c",
            "days_left", "worst_cluster", "worst_cluster_pnl_c"]
    br = T["trend_by_rule"]
    for hs in (1.0, 0.5):
        m = br[(br.kind == "monthly") & (br.half_spread_c == hs)]
        for d in ("Both trends", "Trending up", "Trending down"):
            for c in ["All coins"] + COINS:
                out += [f"## {c}, {d}, monthly, mid ∓ {hs:g}c", "", md(m[(m.coin == c) & (m.direction == d)][cols]), ""]
    out += ["## Decision rule (plan: reports/trend_rules_spec.md)", "", md(T["trend_decision"]), ""]
    e = T["trend_equity_summary"]
    for c in ["All coins"] + COINS:
        x = e[e.coin == c][["rule", "book", "label", "final_usd", "return_pct", "ann_return_pct", "ann_vol_pct", "sharpe",
                            "max_drawdown_pct", "worst_month", "worst_month_pct", "mean_deployed_pct", "peak_deployed_pct",
                            "days_traded", "entries", "days_capped"]]
        out += [f"## $10,000 account: {c}", "",
                "Book 'trend only': the rule on trending days, cash idle otherwise. Book 'live book': R3c in Stressed plus the "
                "rule on trending days ('none' = R3c in Stressed alone). Annual return compounds over the 2.03 years; volatility "
                "and Sharpe (risk-free rate 0) from daily changes in the marked value.", "", md(x, 2), ""]
    h = T["trend_halves"]; h = h[(h.half_spread_c == 1.0) & (h.direction == "Both trends")]
    hp = h.pivot_table(index="rule", columns=["coin", "half"], values="pnl_c", sort=False).round(2)
    hp.columns = [f"{a} {b}" for a, b in hp.columns]
    out += ["## Sample halves: P&L c per $1 by settlement period", "", md(hp.reset_index()), ""]
    g = T["trend_good_only"]; g = g[(g.kind == "monthly") & (g.half_spread_c == 1.0) & (g.direction == "Both trends")]
    out += ["## Good-smile days only: P&L c per $1", "", md(g.pivot_table(index="rule", columns="coin", values="pnl_c", sort=False).round(2).reset_index()), ""]
    s = T["trend_by_side"]; s = s[(s.half_spread_c == 1.0) & (s.coin == "All coins")]
    out += ["## By leg and trend side, all coins pooled", "",
            md(s[["rule", "direction", "leg", "trend_side", "trades", "pnl_c", "se_c", "t_stat", "hit_pct", "mid_c", "edge_c"]]), ""]
    sp = T["trend_hist_splits"]
    for coin in ("BTC+ETH", "BTC", "ETH"):
        x = sp[sp.coin == coin][["period", "regime", "subset", "trades", "days", "months", "pnl_c", "se_c", "t_stat", "hit_pct",
                                 "premium_c", "worst_month", "worst_month_pnl_c"]]
        out += [f"## Part B: {coin}, touches sold at flat DVOL fair value", "", md(x), ""]
    out += ["## Part B: by year, BTC+ETH, trending days", "", md(T["trend_hist_by_year"].drop(columns=["coin"])), ""]
    out += ["## Part B calibration: Polymarket period, Step 3 round-level touches, smile vs flat price", "", md(T["trend_hist_calibration"]), ""]
    out += ["## Part B premises (decision criterion 5)", "", md(T["trend_hist_premise"]), ""]
    open(os.path.join(REP, "trend_rules_tables.md"), "w").write("\n".join(out))


def main():
    cv, T = load()
    d = T["trend_decision"]
    pick = d.loc[d.pick, "rule"].iloc[0] if d.pick.any() else "E14"
    fig_equity(cv, pick); fig_equity_by_coin(cv, pick); fig_pnl_by_rule(T["trend_by_rule"]); fig_history(T["trend_hist_splits"])
    tables(T)


if __name__ == "__main__":
    main()

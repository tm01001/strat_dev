"""
report_v2.py - charts (PNG) and markdown tables for reports/backtest_v2.md, from the Step 1-4 outputs.

Writes reports/fig_*.png, reports/smile_coverage.csv and reports/backtest_v2_tables.md (every table, generated).
The narrative report reports/backtest_v2.md is written by hand on top of these.
Usage: python3 model/report_v2.py
"""
import json, os, sys
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE); sys.path.insert(0, ROOT)
REP = os.path.join(ROOT, "reports"); DER = os.path.join(ROOT, "data", "derived"); SMI = os.path.join(ROOT, "data", "smiles")
COINS = ["BTC", "ETH", "SOL"]
REG = ["Calm", "Post-shock decay", "Trending up", "Trending down", "Stressed"]
COL = {"BTC": "#2a6fdb", "ETH": "#7a5cc4", "SOL": "#1aa37a"}
plt.rcParams.update({"figure.dpi": 110, "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True, "grid.alpha": 0.25,
                     "font.size": 9})


def md(df, floatfmt=2):
    df = df.copy()
    for c in df.columns:
        if df[c].dtype.kind == "f": df[c] = df[c].map(lambda v: "" if pd.isna(v) else f"{v:.{floatfmt}f}")
    cols = [str(c) for c in df.columns]
    out = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    out += ["| " + " | ".join(str(v) for v in r) + " |" for r in df.astype(str).values]
    return "\n".join(out)


def smile_coverage():
    rows, day_frames = [], []
    for c in COINS:
        p = os.path.join(SMI, f"{c}.parquet")
        if not os.path.exists(p): continue
        df = pd.read_parquet(p)
        day = df.groupby("date").agg(quality=("day_quality", "first"), window=("window", "first"), n_full=("day_n_full", "first"),
                                     n_strikes=("day_n_strikes", "first"), max_rmse=("day_max_rmse", "first"),
                                     z_min30=("day_z_min30", "first"), z_max30=("day_z_max30", "first"),
                                     atm30=("atm30_iv", "first"), atm30_how=("atm30_how", "first")).reset_index()
        day["coin"] = c; day_frames.append(day)
        fits = df[df.fit != "none"]
        rows.append(dict(coin=c, first=day.date.min(), last=day.date.max(), days=len(day), good=int((day.quality == "good").sum()),
                         thin=int((day.quality == "thin").sum()), unusable=int((day.quality == "unusable").sum()),
                         window_06_10=int((day.window == "06-10").sum()), window_00_10=int((day.window == "00-10").sum()),
                         window_00_24=int((day.window == "00-24").sum()),
                         expiries_per_day=fits.groupby("date").size().median(), strikes_per_expiry=fits.n_strikes.median(),
                         median_rmse_pts=fits.rmse_pts.median(), p90_rmse_pts=fits.rmse_pts.quantile(0.9),
                         butterfly_ok_pct=fits.butterfly_ok.mean() * 100, reduced_fit_pct=(fits.fit == "reduced").mean() * 100,
                         atm30_extrapolated_days=int(day.atm30_how.fillna("").str.startswith("extrap").sum())))
    cov = pd.DataFrame(rows)
    days = pd.concat(day_frames) if day_frames else pd.DataFrame()
    return cov, days


def fig_smile_quality(days):
    fig, axes = plt.subplots(3, 1, figsize=(9, 6.5), sharex=True)
    for ax, c in zip(axes, COINS):
        d = days[days.coin == c].copy()
        if d.empty: continue
        d["dt"] = pd.to_datetime(d.date)
        ax.plot(d.dt, d.atm30, color=COL[c], lw=1, label=f"{c} 30-day ATM vol (smile)")
        bad = d[d.quality != "good"]
        ax.scatter(bad.dt, bad.atm30.fillna(d.atm30.median()), s=8, color="#d1495b", zorder=3, label="day flagged thin / unusable")
        ax.set_ylabel("vol %"); ax.legend(loc="upper right", frameon=True, framealpha=0.9, ncol=2, fontsize=7)
    axes[0].set_title("Deribit smiles from trade history: 30-day ATM vol and days flagged thin / unusable")
    fig.tight_layout(); fig.savefig(os.path.join(REP, "fig_smile_atm30.png")); plt.close(fig)


def fig_regime_pnl(t):
    x = t[(t.regime != "All")]
    fig, axes = plt.subplots(1, 3, figsize=(11, 3.6), sharey=True)
    for ax, c in zip(axes, COINS):
        d = x[(x.coin == c) & (x.set == "pct")].set_index("regime").reindex(REG)
        if d.empty: continue
        i = np.arange(len(REG)); w = 0.38
        ax.bar(i - w / 2, d.pnl_c, w, color=COL[c], label="sold at smile (local vol)")
        ax.bar(i + w / 2, d.pnl_flat_c, w, color="#bbbbbb", label="sold at flat vol (v1 method)")
        ax.errorbar(i - w / 2, d.pnl_c, yerr=1.96 * d.se_c, fmt="none", ecolor="k", lw=0.8, capsize=2)
        ax.axhline(0, color="k", lw=0.6); ax.set_xticks(i); ax.set_xticklabels([r.replace(" ", "\n") for r in REG], fontsize=7)
        ax.set_title(f"{c}: +/-10%, +/-15% touches to month end")
    axes[0].set_ylabel("mean P&L, cents per $1 payout"); axes[0].legend(frameon=False, fontsize=7)
    fig.suptitle("Selling one-touches by regime (bars: 95% interval, clustered by settlement month)", fontsize=9)
    fig.tight_layout(); fig.savefig(os.path.join(REP, "fig_regime_pnl.png")); plt.close(fig)


def fig_distance(t):
    order = ["0-5%", "5-10%", "10-15%", "15-20%", "20-30%"]
    fig, axes = plt.subplots(1, 2, figsize=(10, 3.6), sharey=True)
    for ax, side in zip(axes, ("Reach", "Dip")):
        for c in COINS:
            d = t[(t.coin == c) & (t.side == side)].set_index("dist_bucket").reindex(order)
            ax.plot(order, d.pnl_c, marker="o", color=COL[c], label=c)
        ax.axhline(0, color="k", lw=0.6); ax.set_title(f"{side}: round levels, P&L by distance from spot"); ax.set_xlabel("|level / spot - 1|")
    axes[0].set_ylabel("mean P&L, cents per $1"); axes[0].legend(frameon=False)
    fig.tight_layout(); fig.savefig(os.path.join(REP, "fig_pnl_by_distance.png")); plt.close(fig)


def fig_dte(t):
    order = ["0-3d", "3-7d", "7-14d", "14-21d", "21-31d"]
    fig, ax = plt.subplots(figsize=(6.5, 3.4))
    for c in COINS:
        d = t[(t.coin == c) & (t.set == "round")].set_index("dte_bucket").reindex(order)
        ax.plot(order, d.pnl_c, marker="o", color=COL[c], label=c)
    ax.axhline(0, color="k", lw=0.6); ax.set_ylabel("mean P&L, cents per $1"); ax.set_xlabel("days to month end at sale")
    ax.set_title("Round-level touches: P&L by days to expiry"); ax.legend(frameon=False)
    fig.tight_layout(); fig.savefig(os.path.join(REP, "fig_pnl_by_dte.png")); plt.close(fig)


def fig_cum(touch):
    fig, ax = plt.subplots(figsize=(9, 3.4))
    for c in COINS:
        d = touch[(touch.coin == c) & (touch.set == "pct")]
        if d.empty: continue
        bym = d.groupby("month")[["pnl_lv", "pnl_flat"]].sum().sort_index()
        x = pd.to_datetime(bym.index + "-01")
        ax.plot(x, bym.pnl_lv.cumsum(), color=COL[c], label=f"{c} smile")
        ax.plot(x, bym.pnl_flat.cumsum(), color=COL[c], ls="--", lw=0.9, label=f"{c} flat vol")
    ax.axhline(0, color="k", lw=0.6); ax.set_ylabel("cumulative P&L, \\$ per \\$1 payout per touch")
    ax.set_title("Cumulative P&L by settlement month: 4 touches (+/-10%, +/-15%) sold every day"); ax.legend(frameon=False, ncol=3, fontsize=7)
    fig.tight_layout(); fig.savefig(os.path.join(REP, "fig_cum_pnl.png")); plt.close(fig)


def fig_skew(touch):
    fig, ax = plt.subplots(figsize=(6.5, 3.4))
    for c in COINS:
        d = touch[(touch.coin == c) & (touch.set == "round")].copy()
        if d.empty: continue
        d["b"] = (d.distance_pct / 2.5).round() * 2.5
        g = d.groupby("b").apply(lambda x: ((x.q_lv - x.q_atm) * 100).mean(), include_groups=False)
        g = g[(g.index >= -30) & (g.index <= 30)]
        ax.plot(g.index, g.values, marker=".", color=COL[c], label=c)
    ax.axhline(0, color="k", lw=0.6); ax.set_xlabel("level vs spot, %"); ax.set_ylabel("smile price - flat ATM price, cents")
    ax.set_title("What the smile adds over flat ATM vol (same maturity)"); ax.legend(frameon=False)
    fig.tight_layout(); fig.savefig(os.path.join(REP, "fig_smile_minus_flat.png")); plt.close(fig)


def fig_pm_rich(t):
    if t is None or t.empty: return
    order = ["0-5%", "5-10%", "10-15%", "15-20%", "20-30%", ">30%"]
    m = t[t.kind == "monthly"]
    fig, axes = plt.subplots(1, 2, figsize=(10, 3.6), sharey=True)
    for ax, side in zip(axes, ("Reach", "Dip")):
        for c in COINS:
            d = m[(m.coin == c) & (m.side == side)].set_index("dist_bucket").reindex(order)
            ax.plot(order, d.rich_c, marker="o", color=COL[c], label=c)
        ax.axhline(0, color="k", lw=0.6); ax.set_title(f"Monthly {side} markets: Polymarket mid - smile fair")
        ax.set_xlabel("|level / spot - 1|")
    axes[0].set_ylabel("cents (>0: Polymarket rich)"); axes[0].legend(frameon=False)
    fig.tight_layout(); fig.savefig(os.path.join(REP, "fig_pm_rich_by_distance.png")); plt.close(fig)


def fig_pm_calibration(panel):
    """Monthly ladders: Polymarket mid vs smile fair vs realised resolution, binned by Polymarket mid."""
    if panel is None or panel.empty: return
    x = panel[(panel.kind == "monthly") & panel.q_lv.notna() & panel.resolution.notna() & panel.binance_hit_after.notna()].copy()
    if x.empty: return
    edges = [0, .02, .05, .10, .20, .35, .50, .70, 1.0001]
    labels = ["0-2", "2-5", "5-10", "10-20", "20-35", "35-50", "50-70", "70-100"]
    x["bin"] = pd.cut(x.p_mid, edges, labels=labels, right=False)
    g = x.groupby("bin", observed=True).agg(mid=("p_mid", "mean"), fair=("q_lv", "mean"), real=("resolution", "mean"), n=("p_mid", "size"))
    fig, axes = plt.subplots(1, 2, figsize=(10, 3.6))
    ax = axes[0]; i = np.arange(len(g))
    ax.plot(i, g.mid * 100, marker="o", color="#2a6fdb", label="Polymarket mid (12:00 UTC)")
    ax.plot(i, g.fair * 100, marker="s", color="#e07b39", label="smile fair (local-vol PDE)")
    ax.plot(i, g.real * 100, marker="^", color="#444444", ls="--", label="realised: resolved YES")
    ax.set_xticks(i); ax.set_xticklabels(g.index.astype(str)); ax.set_xlabel("Polymarket mid bucket, cents"); ax.set_ylabel("cents / %")
    ax.set_title("Monthly ladders, BTC+ETH+SOL: price vs fair vs outcome"); ax.legend(frameon=False, fontsize=7)
    ax = axes[1]
    ax.bar(i - 0.2, (g.mid - g.fair) * 100, 0.4, color="#2a6fdb", label="mid - smile fair")
    ax.bar(i + 0.2, (g.mid - g.real) * 100, 0.4, color="#bbbbbb", label="mid - realised")
    ax.axhline(0, color="k", lw=0.6); ax.set_xticks(i); ax.set_xticklabels(g.index.astype(str))
    ax.set_xlabel("Polymarket mid bucket, cents"); ax.set_ylabel("cents (>0: Polymarket rich)")
    ax.set_title("Richness by price bucket (realised: noisy, few months)"); ax.legend(frameon=False, fontsize=7)
    fig.tight_layout(); fig.savefig(os.path.join(REP, "fig_pm_calibration.png")); plt.close(fig)
    g.reset_index().to_csv(os.path.join(REP, "pm_calibration_monthly.csv"), index=False, float_format="%.4g")


def main():
    os.makedirs(REP, exist_ok=True)
    parts = ["# Backtest v2: generated tables\n", "Generated by `model/report_v2.py`; see `backtest_v2.md` for the narrative.\n"]
    cov, days = smile_coverage()
    if len(cov):
        cov.to_csv(os.path.join(REP, "smile_coverage.csv"), index=False, float_format="%.4g")
        days.to_csv(os.path.join(REP, "smile_days.csv"), index=False, float_format="%.4g")
        parts += ["## Smile coverage (Step 1)\n", md(cov), ""]
        fig_smile_quality(days)
        thin = days[days.quality != "good"][["coin", "date", "quality", "window", "n_full", "n_strikes", "max_rmse", "z_min30", "z_max30"]]
        thin.to_csv(os.path.join(REP, "smile_days_not_good.csv"), index=False, float_format="%.3g")
    files = {n: os.path.join(REP, f"v2_{n}.csv") for n in ("by_regime", "by_regime_good_only", "by_level_pct", "by_distance_round", "by_dte", "by_regime_side")}
    if os.path.exists(files["by_regime"]):
        T = {n: pd.read_csv(f) for n, f in files.items() if os.path.exists(f)}
        keep = ["coin", "set", "regime", "trades", "days", "months", "ess", "pnl_c", "se_c", "t_stat", "hit_pct", "premium_c",
                "worst_month", "worst_month_pnl_c", "pnl_flat_c", "pnl_atm_c", "lv_minus_flat_c", "lv_minus_atm_c"]
        for n, t in T.items():
            parts += [f"## Step 3: {n.replace('_', ' ')}\n", md(t[[c for c in keep + ['label', 'side', 'dist_bucket', 'dte_bucket'] if c in t.columns]]), ""]
        fig_regime_pnl(T["by_regime"]); fig_distance(T["by_distance_round"]); fig_dte(T["by_dte"])
        touch = pd.concat([pd.read_parquet(os.path.join(DER, f"{c}_touches_v2.parquet")) for c in COINS
                           if os.path.exists(os.path.join(DER, f"{c}_touches_v2.parquet"))])
        fig_cum(touch); fig_skew(touch)
    pm = {n: os.path.join(REP, f"{n}.csv") for n in ("pm_pnl_by_regime", "pm_pnl_with_fair", "pm_pnl_rich_only", "pm_pnl_by_distance",
                                                         "pm_rich_by_regime", "pm_rich_by_distance")}
    if os.path.exists(pm["pm_rich_by_distance"]):
        for n, f in pm.items():
            if os.path.exists(f): parts += [f"## Step 4: {n.replace('_', ' ')}\n", md(pd.read_csv(f)), ""]
        fig_pm_rich(pd.read_csv(pm["pm_rich_by_distance"]))
        pp = os.path.join(DER, "pm_panel.parquet")
        if os.path.exists(pp):
            fig_pm_calibration(pd.read_parquet(pp))
            if os.path.exists(os.path.join(REP, "pm_calibration_monthly.csv")):
                parts += ["## Step 4: calibration, monthly ladders\n", md(pd.read_csv(os.path.join(REP, "pm_calibration_monthly.csv")), 4), ""]
        if os.path.exists(os.path.join(DER, "pm_meta.json")):
            parts += ["## Step 4: discovery and data\n", "```\n" + json.dumps(json.load(open(os.path.join(DER, "pm_meta.json"))), indent=1) + "\n```\n"]
    open(os.path.join(REP, "backtest_v2_tables.md"), "w").write("\n".join(parts))
    print("wrote", os.path.join(REP, "backtest_v2_tables.md"))


if __name__ == "__main__":
    main()

"""
stress_defs_bt.py - alternative definitions of the Stressed regime, tested against the current one with the R3c
selling rule (sell YES when bid - fee - smile fair >= 1c) on the Step 4 Polymarket panel.

The plan (signals, variants, statistics, decision rule) was fixed before any P&L was run: reports/stress_defs_spec.md.
Results: reports/stress_defs.md, CSVs reports/sd_*.csv, charts reports/fig_sd_*.png.

Signals for trade day D (per coin; nothing known after D 10:00 UTC is used, the panel is observed at 12:00 UTC):
  H   HAR forecast above implied (VRP < 0) on bar D-1        - half of the current Stressed rule
  R   RV7 / RV30 > 1.3 on bar D-1                            - the other half of the current Stressed rule
  T   inverted term structure: 7-day ATM vol > 30-day ATM vol on day D's 08:00 smile (trades 06-10 UTC; when that
      day's smile needed trades to 24:00, the day before's smile is used)
  V   implied vol high in its own range: bar D-1's implied at or above the 80th percentile of its last 90 bars
  M   recent large move: the largest |daily return| in the last 7 bars (to bar D-1) is at least 2.5 implied daily
      standard deviations (implied of the bar before each move / sqrt(365))
"Implied" is the regime's implied: DVOL for BTC and ETH, the 30-day ATM smile vol for SOL (as in regime_core).
The current Stressed regime is H or R (regime_core: VRP < 0 or RATIO > 1.3).

Usage: python3 model/stress_defs_bt.py [--overlap-only]
"""
import argparse, math, os, sys
from datetime import date, timedelta
import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE); sys.path.insert(0, ROOT)
import smiles as sm                                                                     # noqa: E402
from backtest_v2 import DERIVED, REPORTS                                                # noqa: E402

COINS = ("BTC", "ETH", "SOL")
SIGNALS = ("H", "R", "T", "V", "M")
SIG_LABEL = {"H": "HAR forecast > implied", "R": "RV7/RV30 > 1.3", "T": "Inverted term structure (7d ATM > 30d ATM)",
             "V": "Implied >= 80th pct of last 90 days", "M": "Daily move >= 2.5 implied sd in last 7 days"}
RATIO_MAX = 1.3                          # regime_core's Stressed threshold on RV7 / RV30
TS_SHORT, TS_LONG = 7, 30                # term-structure tenors, days
IV_WIN, IV_MIN, IV_PCT = 90, 60, 80      # implied percentile: window (bars), minimum observations, threshold
MOVE_WIN, MOVE_Z = 7, 2.5                # large move: look-back (bars), threshold in implied daily sd
FIRST_DAY = "2024-11-21"                 # first day with a smile


# ---------------------------------------------------------------- signals
def term_structure(coin):
    """date -> (smile window, ATM vol at 7 and 30 days, how the 7-day point was obtained, day quality), one row per smile day."""
    sdf = sm.load(coin)
    rows = []
    for d, g in sdf[sdf.fit != "none"].groupby("date"):
        s = sm.Surface(g.to_dict("records"))
        if not len(s): continue
        a7, h7 = s.atm_vol(TS_SHORT / 365); a30, _ = s.atm_vol(TS_LONG / 365)
        rows.append(dict(smile_date=d, window=g.window.iloc[0], atm7=a7 * 100, atm30=a30 * 100, how7=h7,
                         day_quality=g.day_quality.iloc[0]))
    return pd.DataFrame(rows).set_index("smile_date")


def iv_percentile(iv, win=IV_WIN, min_obs=IV_MIN):
    """Share (%) of the last `win` observations (today included) at or below today's; NaN with fewer than min_obs."""
    def pct(w):
        w2 = w[~np.isnan(w)]
        return np.nan if np.isnan(w[-1]) or len(w2) < min_obs else (w2 <= w[-1]).mean() * 100
    return pd.Series(iv).rolling(win, min_periods=1).apply(pct, raw=True).to_numpy()


def build_signals(coin):
    """One row per trade day D from FIRST_DAY: regime inputs of bar D-1, D's term structure, and the five flags."""
    rg = pd.read_parquet(os.path.join(DERIVED, f"{coin}_regimes_v2.parquet")).reset_index(drop=True)
    assert (pd.to_datetime(rg.date).diff().dt.days.dropna() == 1).all(), "regime bars must be daily and gap-free"
    r = np.log(rg.close).diff()
    z = r.abs() / (rg.implied.shift(1) / 100 / math.sqrt(365))
    rg["har"] = rg.implied - rg.vrp
    rg["maxz7"] = z.rolling(MOVE_WIN, min_periods=MOVE_WIN).max()
    rg["iv_pct90"] = iv_percentile(rg.implied.to_numpy(float))
    rg["ret7_pct"] = (rg.close / rg.close.shift(7) - 1) * 100
    rg["ret30_pct"] = (rg.close / rg.close.shift(30) - 1) * 100
    rg["date"] = (pd.to_datetime(rg.date) + pd.Timedelta(days=1)).dt.strftime("%Y-%m-%d")   # bar D-1 -> trade day D
    x = rg[rg.date >= FIRST_DAY].copy()
    ts = term_structure(coin)
    picked = []
    for D in x.date:
        use = D
        if D not in ts.index or ts.loc[D, "window"] == "00-24":           # a 00-24 window has trades after 12:00 UTC
            use = (date.fromisoformat(D) - timedelta(days=1)).isoformat()
        picked.append(ts.loc[use].to_dict() | dict(ts_smile_date=use) if use in ts.index else
                      dict(atm7=np.nan, atm30=np.nan, how7=None, ts_smile_date=None))
    tsx = pd.DataFrame(picked, index=x.index)
    x = pd.concat([x, tsx[["atm7", "atm30", "how7", "ts_smile_date"]]], axis=1)
    x["slope"] = x.atm7 - x.atm30
    x["coin"] = coin
    x["H"] = x.vrp < 0
    x["R"] = x.ratio > RATIO_MAX
    x["T"] = x.slope > 0
    x["V"] = x.iv_pct90 >= IV_PCT
    x["M"] = x.maxz7 >= MOVE_Z
    x["complete"] = x[["vrp", "ratio", "slope", "iv_pct90", "maxz7"]].notna().all(axis=1) & x.regime.notna()
    x["S_cur"] = x.H | x.R
    bad = x.complete & (x.S_cur != (x.regime == "Stressed"))
    assert not bad.any(), f"{coin}: H or R does not reproduce the stored Stressed regime on {int(bad.sum())} days"
    cols = ["coin", "date", "regime", "implied", "har", "vrp", "ratio", "atm7", "atm30", "slope", "how7", "ts_smile_date",
            "iv_pct90", "maxz7", "ret7_pct", "ret30_pct", "close", "complete", "S_cur"] + list(SIGNALS)
    return x[cols].reset_index(drop=True)


def all_signals():
    return pd.concat([build_signals(c) for c in COINS], ignore_index=True)


# ---------------------------------------------------------------- overlap (no P&L)
def phi(a, b):
    a = a.astype(float); b = b.astype(float)
    return float(np.corrcoef(a, b)[0, 1]) if a.std() > 0 and b.std() > 0 else np.nan


def overlap_pairs(sig, sample):
    """Per coin (and all coins stacked): every ordered pair of signals plus the current Stressed rule (S)."""
    rows = []
    names = list(SIGNALS) + ["S"]
    for coin in COINS + ("All coins",):
        g = sig if coin == "All coins" else sig[sig.coin == coin]
        g = g.assign(S=g.S_cur)
        for a in names:
            for b in names:
                A, B = g[a].to_numpy(bool), g[b].to_numpy(bool)
                rows.append(dict(sample=sample, coin=coin, a=a, b=b, days=len(g), rate_a_pct=A.mean() * 100,
                                 rate_b_pct=B.mean() * 100, phi=phi(A, B),
                                 agree_pct=(A == B).mean() * 100,
                                 jaccard=(A & B).sum() / max((A | B).sum(), 1),
                                 p_b_given_a_pct=(A & B).sum() / A.sum() * 100 if A.sum() else np.nan))
    return pd.DataFrame(rows)


def overlap_summary(sig, sample):
    """Per coin and signal: how often it fires, how much of it lies outside the current Stressed regime, how often it
    fires for all three coins on the same day, and its tilt to falling markets (bar D-1's 30-day return)."""
    rows = []
    wide = sig.pivot_table(index="date", columns="coin", values=list(SIGNALS) + ["S_cur"], aggfunc="first")
    for coin in COINS + ("All coins",):
        g = sig if coin == "All coins" else sig[sig.coin == coin]
        for s in list(SIGNALS) + ["S_cur"]:
            A = g[s].to_numpy(bool)
            w = wide[s].dropna()
            all3 = (w.astype(bool).all(axis=1)).sum()
            any3 = (w.astype(bool).any(axis=1)).sum()
            rows.append(dict(sample=sample, coin=coin, signal=s, label=SIG_LABEL.get(s, "Current Stressed (H or R)"),
                             days=len(g), fires_pct=A.mean() * 100,
                             outside_current_pct_of_its_days=(A & ~g.S_cur.to_numpy(bool)).sum() / A.sum() * 100 if A.sum() else np.nan,
                             adds_pct_of_all_days=(A & ~g.S_cur.to_numpy(bool)).mean() * 100,
                             all_three_coins_pct_of_any=all3 / any3 * 100 if any3 else np.nan,
                             ret30_mean_when_on=g.ret30_pct[A].mean(), ret30_mean_when_off=g.ret30_pct[~A].mean(),
                             falling30_pct_when_on=(g.ret30_pct[A] < 0).mean() * 100,
                             median_spell_days=spell_median(g, s)))
    return pd.DataFrame(rows)


def spell_median(g, s):
    """Median length (days) of consecutive runs of the signal, per coin."""
    lens = []
    for _, x in g.groupby("coin"):
        v = x.sort_values("date")[s].to_numpy(bool); n = 0
        for b in v:
            if b: n += 1
            elif n: lens.append(n); n = 0
        if n: lens.append(n)
    return float(np.median(lens)) if lens else np.nan


def continuous_corr(sig):
    """Spearman correlations of the underlying scores (sign set so that higher = more stressed)."""
    sc = pd.DataFrame(dict(coin=sig.coin, H=-sig.vrp, R=sig.ratio, T=sig.slope, V=sig.iv_pct90, M=sig.maxz7))
    rows = []
    for coin in COINS + ("All coins",):
        g = sc if coin == "All coins" else sc[sc.coin == coin]
        c = g[list(SIGNALS)].corr("spearman")
        for a in SIGNALS:
            for b in SIGNALS:
                rows.append(dict(coin=coin, a=a, b=b, spearman=c.loc[a, b]))
    return pd.DataFrame(rows)


def candidate_days(sig):
    """Coin-days with at least one monthly-ladder market passing R3c (bid - fee - fair >= 1c at bid = mid - 1c).
    Uses prices and fair values only, no outcomes."""
    from viewfree_bt import signal_frame, BAND
    tr = signal_frame(pd.read_parquet(BAND))
    tr = tr[(tr.kind == "monthly") & (tr.half_spread_c == 1.0) & tr.R3c]
    keys = set(zip(tr.coin, tr.date))
    return sig[[k in keys for k in zip(sig.coin, sig.date)]]


def write_overlap(sig):
    comp = sig[sig.complete]
    cand = candidate_days(comp)
    T = {"sd_overlap_pairs": pd.concat([overlap_pairs(comp, "all days"), overlap_pairs(cand, "R3c candidate days")]),
         "sd_overlap_summary": pd.concat([overlap_summary(comp, "all days"), overlap_summary(cand, "R3c candidate days")]),
         "sd_overlap_spearman": continuous_corr(comp)}
    for name, t in T.items(): t.to_csv(os.path.join(REPORTS, f"{name}.csv"), index=False, float_format="%.4g")
    sig.to_csv(os.path.join(REPORTS, "sd_signals_daily.csv"), index=False, float_format="%.4g")
    return T


def print_overlap(T):
    pd.set_option("display.width", 250)
    s = T["sd_overlap_summary"]
    print(s.round(1).to_string())
    p = T["sd_overlap_pairs"]
    for smp in p["sample"].unique():
        for coin in COINS + ("All coins",):
            x = p[(p["sample"] == smp) & (p.coin == coin)]
            print(f"\n{smp} | {coin} | phi"); print(x.pivot(index="a", columns="b", values="phi").round(2).to_string())
            print(f"{smp} | {coin} | P(col | row) %"); print(x.pivot(index="a", columns="b", values="p_b_given_a_pct").round(0).to_string())
    c = T["sd_overlap_spearman"]
    print("\nSpearman, all coins"); print(c[c.coin == "All coins"].pivot(index="a", columns="b", values="spearman").round(2).to_string())


def main(overlap_only=False):
    sig = all_signals()
    T = write_overlap(sig)
    print_overlap(T)
    if overlap_only: return T


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--overlap-only", action="store_true", help="signals and overlap tables only (no P&L)")
    a = ap.parse_args()
    main(a.overlap_only)

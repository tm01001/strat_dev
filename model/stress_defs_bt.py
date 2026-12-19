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
    rg["maxz14"] = z.rolling(14, min_periods=14).max()                                  # sensitivity only
    rg["iv_pct90"] = iv_percentile(rg.implied.to_numpy(float))
    rg["iv_pct180"] = iv_percentile(rg.implied.to_numpy(float), win=180)                # sensitivity only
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
            "iv_pct90", "iv_pct180", "maxz7", "maxz14", "ret7_pct", "ret30_pct", "close", "complete", "S_cur"] + list(SIGNALS)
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


# ---------------------------------------------------------------- variants (fixed in reports/stress_defs_spec.md)
def _vote(x, cols, k):
    return x[list(cols)].astype(int).sum(axis=1).to_numpy() >= k


# id -> (label, mask on a frame with the signal columns, number of inputs)
VARIANTS = {
    "ALL": ("No regime filter (reference)", lambda x: np.ones(len(x), bool), 0),
    "CUR": ("Today's Stressed: H or R (baseline, live)", lambda x: (x.H | x.R).to_numpy(), 2),
    "H": ("H: HAR forecast > implied", lambda x: x.H.to_numpy(), 1),
    "R": ("R: RV7/RV30 > 1.3", lambda x: x.R.to_numpy(), 1),
    "T": ("T: inverted term structure", lambda x: x["T"].to_numpy(), 1),
    "V": ("V: implied >= 80th pct of 90 days", lambda x: x.V.to_numpy(), 1),
    "M": ("M: move >= 2.5 sd in 7 days", lambda x: x.M.to_numpy(), 1),
    "CUR&T": ("Today's rule and T", lambda x: ((x.H | x.R) & x["T"]).to_numpy(), 3),
    "CUR&V": ("Today's rule and V", lambda x: ((x.H | x.R) & x.V).to_numpy(), 3),
    "CUR|T": ("Today's rule or T", lambda x: ((x.H | x.R) | x["T"]).to_numpy(), 3),
    "CUR|V": ("Today's rule or V", lambda x: ((x.H | x.R) | x.V).to_numpy(), 3),
    "VOTE2": ("At least 2 of H, T, V, M", lambda x: _vote(x, "HTVM", 2), 4),
    "MKT2": ("At least 2 of T, V, M (market only)", lambda x: _vote(x, "TVM", 2), 3),
    "MKT1": ("Any of T, V, M (market only)", lambda x: _vote(x, "TVM", 1), 3),
}
# sensitivity (reported, not used for the decision): single signals with other parameters
SENS = {
    "T+2": ("T with a 2-pt margin (7d - 30d >= 2)", lambda x: (x.slope >= 2).to_numpy()),
    "V70": ("V at the 70th percentile", lambda x: (x.iv_pct90 >= 70).to_numpy()),
    "V90": ("V at the 90th percentile", lambda x: (x.iv_pct90 >= 90).to_numpy()),
    "V180": ("V over 180 bars", lambda x: (x.iv_pct180 >= IV_PCT).to_numpy()),
    "M2.0": ("M at 2.0 sd", lambda x: (x.maxz7 >= 2.0).to_numpy()),
    "M3.0": ("M at 3.0 sd", lambda x: (x.maxz7 >= 3.0).to_numpy()),
    "M14": ("M over 14 bars", lambda x: (x.maxz14 >= MOVE_Z).to_numpy()),
}
ALL_V = {k: v[:2] for k, v in VARIANTS.items()} | SENS
HALF_SPLIT = "2025-12-01"                 # calendar split for account Sharpe (matches the per-trade halves by event)
BOOT_N, BOOT_BLOCK, BOOT_SEED = 2000, 30, 20261219


def trade_frame(sig):
    """viewfree_bt trades (R3c flag, P&L, clusters, halves) on coin-days with every signal defined, plus the signal
    columns, every variant's flag, good-smile flag and month direction."""
    from viewfree_bt import signal_frame, BAND, good_days, event_direction
    band = pd.read_parquet(BAND)
    tr = signal_frame(band)
    tr = tr.merge(good_days(), on=["coin", "date"], how="left")
    tr = tr.merge(event_direction(band), left_on="event", right_index=True, how="left")
    cols = ["coin", "date", "regime", "slope", "iv_pct90", "iv_pct180", "maxz7", "maxz14", "S_cur"] + list(SIGNALS)
    tr = tr.merge(sig.loc[sig.complete, cols].rename(columns={"regime": "regime_sig"}), on=["coin", "date"], how="inner")
    assert (tr.regime.fillna("") == tr.regime_sig.fillna("")).all(), "panel regime and signal regime disagree"
    for vid, (_, fn) in ALL_V.items(): tr["v_" + vid] = fn(tr)
    return tr, band


def sel(tr, vid):
    return tr[tr.R3c.to_numpy() & tr["v_" + vid].to_numpy()]


def by_variant(tr, extra_keys=(), ids=None):
    """One row per coin (and all coins pooled) x kind x half-spread x variant [x extra keys]: R3c trades in the variant."""
    from viewfree_bt import stats_row
    ids = ids or list(VARIANTS)
    rows = []
    for (kind, hs), g in tr.groupby(["kind", "half_spread_c"]):
        for coin in COINS + ("All coins",):
            gc = g if coin == "All coins" else g[g.coin == coin]
            if gc.empty: continue
            cl = "pool_cluster" if coin == "All coins" else "event"
            for ek, ge in (gc.groupby(list(extra_keys)) if extra_keys else [((), gc)]):
                ek = ek if isinstance(ek, tuple) else (ek,)
                base = int(ge.R3c.sum())
                for vid in ids:
                    d = sel(ge, vid)
                    rows.append(dict(coin=coin, kind=kind, half_spread_c=hs, **dict(zip(extra_keys, ek)), variant=vid,
                                     label=ALL_V[vid][0], **stats_row(d, cl, base)))
    out = pd.DataFrame(rows).rename(columns={"share_pct": "share_of_r3c_pct"})
    return out


# ---------------------------------------------------------------- $10,000 accounts
def equity_curves(tr, band, ids=None):
    """Monthly ladders, bid = mid - 1c, R3c trades in each variant. Per coin a $10,000 account; 'All coins' = three
    $3,333.33 accounts summed (as viewfree_bt.equity_curves)."""
    from viewfree_bt import settle_days, simulate, START_CASH
    from touchlib import fee
    ids = ids or list(VARIANTS)
    done = band[(band.kind == "monthly") & band.resolution.notna() & band.binance_hit_after.notna()]
    t = tr[(tr.kind == "monthly") & (tr.half_spread_c == 1.0)]
    d0 = date.fromisoformat(FIRST_DAY)
    d1 = max(date.fromisoformat(w[:10]) for w in done.window_end.unique()) + timedelta(days=1)
    calendar = [d0 + timedelta(days=i) for i in range((d1 - d0).days + 1)]
    curves = []
    for coin in COINS:
        pc = done[done.coin == coin]
        marks = {(m, date.fromisoformat(d)): p for m, d, p in zip(pc.market_id, pc.date, pc.p_mid)}
        settle = settle_days(pc)
        tc = t[t.coin == coin]
        for vid in ids:
            s = sel(tc, vid)
            entries = {}
            for m, d, px in zip(s.market_id, s.date, s.sell_px):
                entries.setdefault(date.fromisoformat(d), []).append((m, 1.0 - px + fee(px)))
            for acct, cash0 in ((coin, START_CASH), ("All coins", START_CASH / 3)):
                c = simulate(entries, marks, settle, calendar, start_cash=cash0)
                c["coin"], c["account"], c["variant"] = coin, acct, vid
                curves.append(c)
    cv = pd.concat(curves, ignore_index=True)
    per_coin = cv[cv.account != "All coins"].drop(columns="account")
    combo = (cv[cv.account == "All coins"].groupby(["variant", "date"], sort=False)
             .agg(cash=("cash", "sum"), open_value=("open_value", "sum"), value=("value", "sum"), entries=("entries", "sum"),
                  capped=("capped", "sum")).reset_index())
    combo["coin"] = "All coins"
    return pd.concat([per_coin, combo], ignore_index=True)


def sharpe(dr):
    dr = np.asarray(dr, float)
    sd = dr.std(ddof=1) if len(dr) > 1 else np.nan
    return dr.mean() * 365 / (sd * math.sqrt(365)) if sd and sd > 0 else np.nan


def month_direction(sig):
    """(coin, 'YYYY-MM') -> 'up'/'down': the coin's 08:00 UTC price on the 1st of the next month vs the 1st of the month
    (bar closes from the regime series; derived). 'All coins' = the direction of at least two of the three coins."""
    px = sig.set_index(["coin", "date"]).close
    out = {}
    months = sorted({d[:7] for d in sig.date})
    for coin in COINS:
        s = px.loc[coin]
        for m in months:
            y, mo = int(m[:4]), int(m[5:])
            nxt = f"{y + (mo == 12)}-{(mo % 12) + 1:02d}-01"
            first = s[s.index >= f"{m}-01"]
            if nxt in s.index and len(first): out[(coin, m)] = "up" if s.loc[nxt] > first.iloc[0] else "down"
    for m in months:
        v = [out.get((c, m)) for c in COINS]
        if None not in v: out[("All coins", m)] = "up" if sum(x == "up" for x in v) >= 2 else "down"
    return out


def account_stats(g, start, mdir):
    g = g.sort_values("date"); v = g.value.to_numpy(); dts = pd.to_datetime(g.date).to_numpy()
    peak = np.maximum.accumulate(v); dd = (v / peak - 1).min() * 100
    dr = np.diff(v) / v[:-1]; ddate = dts[1:]
    years = (len(v) - 1) / 365.0
    vol = dr.std(ddof=1) * math.sqrt(365)
    me = g.set_index(pd.to_datetime(g.date)).value.resample("ME").last()
    mret = me.pct_change(); mret.iloc[0] = me.iloc[0] / start - 1
    coin = g.coin.iloc[0]
    md = pd.Series([mdir.get((coin, d.strftime("%Y-%m"))) for d in mret.index], index=mret.index)
    split = np.datetime64(HALF_SPLIT)
    return dict(start_usd=start, final_usd=v[-1], return_pct=(v[-1] / start - 1) * 100, years=years,
                ann_return_pct=((v[-1] / start) ** (1 / years) - 1) * 100 if v[-1] > 0 else np.nan,
                ann_vol_pct=vol * 100, sharpe=sharpe(dr),
                sharpe_h1=sharpe(dr[ddate < split]), sharpe_h2=sharpe(dr[ddate >= split]),
                max_drawdown_pct=dd, worst_month=mret.idxmin().strftime("%Y-%m"), worst_month_pct=mret.min() * 100,
                up_months=int((md == "up").sum()), down_months=int((md == "down").sum()),
                mean_month_ret_up_pct=mret[md == "up"].mean() * 100, mean_month_ret_down_pct=mret[md == "down"].mean() * 100,
                mean_deployed_pct=(g.open_value / g.value).mean() * 100, peak_deployed_pct=(g.open_value / g.value).max() * 100,
                entries=int(g.entries.sum()), days_capped=int((g.capped > 0).sum()))


def equity_summary(cv, sig):
    from viewfree_bt import START_CASH
    mdir = month_direction(sig)
    rows = []
    for (coin, vid), g in cv.groupby(["coin", "variant"], sort=False):
        rows.append(dict(coin=coin, variant=vid, label=ALL_V[vid][0], **account_stats(g, START_CASH, mdir)))
    return pd.DataFrame(rows)


def bootstrap_vs_cur(cv, ids=None, n=BOOT_N, block=BOOT_BLOCK, seed=BOOT_SEED):
    """Paired circular block bootstrap of the all-coins daily returns: share of resamples where Sharpe(variant) >
    Sharpe(CUR), and the 5th / 95th percentile of the difference. Information only."""
    ids = ids or [v for v in VARIANTS if v != "CUR"]
    a = cv[cv.coin == "All coins"]
    R = {vid: (lambda v: np.diff(v) / v[:-1])(a[a.variant == vid].sort_values("date").value.to_numpy()) for vid in ids + ["CUR"]}
    N = len(R["CUR"]); rng = np.random.default_rng(seed)
    starts = rng.integers(0, N, size=(n, -(-N // block)))
    idx = ((starts[:, :, None] + np.arange(block)[None, None, :]) % N).reshape(n, -1)[:, :N]
    def sh(m):
        sd = m.std(axis=1, ddof=1)
        return np.where(sd > 0, m.mean(axis=1) * math.sqrt(365) / np.where(sd > 0, sd, 1), np.nan)
    base = sh(R["CUR"][idx])
    rows = []
    for vid in ids:
        diff = sh(R[vid][idx]) - base
        rows.append(dict(variant=vid, label=ALL_V[vid][0], sharpe_diff=sharpe(R[vid]) - sharpe(R["CUR"]),
                         share_better_pct=np.nanmean(diff > 0) * 100, diff_p05=np.nanpercentile(diff, 5),
                         diff_p95=np.nanpercentile(diff, 95)))
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- decision rule (reports/stress_defs_spec.md)
def decision(tab, dirs, eq):
    t = tab[(tab.kind == "monthly") & (tab.half_spread_c == 1.0)].set_index(["coin", "variant"])
    up = dirs[(dirs.kind == "monthly") & (dirs.half_spread_c == 1.0) & (dirs.coin == "All coins") &
              (dirs.month_dir == "up month")].set_index("variant")
    e = eq.set_index(["coin", "variant"])
    c0 = e.loc[("All coins", "CUR")]
    rows = []
    for vid in VARIANTS:
        if vid == "CUR": continue
        ea = e.loc[("All coins", vid)]
        coins_better = [c for c in COINS if e.loc[(c, vid), "sharpe"] > e.loc[(c, "CUR"), "sharpe"]]
        up_v = up.loc[vid, "pnl_c"] if vid in up.index else np.nan
        min_tr = int(min(t.loc[(c, vid), "trades"] for c in COINS))
        c1 = ea.sharpe > c0.sharpe
        c2 = len(coins_better) >= 2
        c3 = bool(ea.sharpe_h1 > c0.sharpe_h1 and ea.sharpe_h2 > c0.sharpe_h2)
        c4 = bool(up_v >= up.loc["CUR", "pnl_c"]) if not np.isnan(up_v) else False
        c5 = min_tr >= 150
        rows.append(dict(variant=vid, label=VARIANTS[vid][0], inputs=VARIANTS[vid][2], sharpe=ea.sharpe,
                         sharpe_vs_cur=ea.sharpe - c0.sharpe, c1_sharpe_better=bool(c1),
                         coins_sharpe_better=" ".join(coins_better), c2_two_coins=c2,
                         sharpe_h1=ea.sharpe_h1, sharpe_h2=ea.sharpe_h2, c3_both_halves=c3,
                         up_month_pnl_c=up_v, c4_up_months=c4, min_trades_per_coin=min_tr, c5_trades=c5,
                         qualifies=bool(c1 and c2 and c3 and c4 and c5),
                         pooled_pnl_c=t.loc[("All coins", vid), "pnl_c"], pooled_t=t.loc[("All coins", vid), "t_stat"],
                         final_usd=ea.final_usd, max_drawdown_pct=ea.max_drawdown_pct))
    rows.insert(0, dict(variant="CUR", label=VARIANTS["CUR"][0], inputs=2, sharpe=c0.sharpe, sharpe_vs_cur=0.0,
                        sharpe_h1=c0.sharpe_h1, sharpe_h2=c0.sharpe_h2, up_month_pnl_c=up.loc["CUR", "pnl_c"],
                        min_trades_per_coin=int(min(t.loc[(c, "CUR"), "trades"] for c in COINS)), qualifies=None,
                        pooled_pnl_c=t.loc[("All coins", "CUR"), "pnl_c"], pooled_t=t.loc[("All coins", "CUR"), "t_stat"],
                        final_usd=c0.final_usd, max_drawdown_pct=c0.max_drawdown_pct))
    out = pd.DataFrame(rows)
    q = out[out.qualifies == True].sort_values("sharpe", ascending=False)                     # noqa: E712
    pick = "CUR"
    if len(q):
        top = q.iloc[0]
        near = q[q.sharpe >= top.sharpe - 0.1].sort_values(["inputs", "sharpe"], ascending=[True, False])
        pick = near.iloc[0].variant
    out["pick"] = out.variant == pick
    return out


# ---------------------------------------------------------------- run
def write_backtest(sig):
    tr, band = trade_frame(sig)
    mo = tr[tr.kind == "monthly"]
    T = {"sd_by_variant": by_variant(tr), "sd_halves": by_variant(tr, ("half",)),
         "sd_good_only": by_variant(tr[tr.day_quality == "good"]), "sd_by_direction": by_variant(mo, ("month_dir",)),
         "sd_by_side": by_variant(mo, ("side",)), "sd_sensitivity": by_variant(mo, ids=["CUR"] + list(SENS))}
    cv = equity_curves(tr, band, list(VARIANTS) + list(SENS))
    T["sd_equity_summary"] = equity_summary(cv, sig)
    T["sd_bootstrap"] = bootstrap_vs_cur(cv)
    T["sd_decision"] = decision(T["sd_by_variant"], T["sd_by_direction"], T["sd_equity_summary"][T["sd_equity_summary"].variant.isin(list(VARIANTS))])
    for name, t in T.items(): t.to_csv(os.path.join(REPORTS, f"{name}.csv"), index=False, float_format="%.4g")
    cv.to_csv(os.path.join(REPORTS, "sd_equity_daily.csv.gz"), index=False, float_format="%.2f")
    pd.set_option("display.width", 250)
    print(T["sd_decision"].round(2).to_string())
    m = T["sd_by_variant"]; m = m[(m.kind == "monthly") & (m.half_spread_c == 1.0)]
    print(m.pivot_table(index="variant", columns="coin", values="pnl_c", sort=False).round(2).to_string())
    print(m.pivot_table(index="variant", columns="coin", values="trades", sort=False).to_string())
    e = T["sd_equity_summary"]
    print(e.pivot_table(index="variant", columns="coin", values="sharpe", sort=False).round(2).to_string())
    return T, cv


def main(overlap_only=False):
    sig = all_signals()
    T = write_overlap(sig)
    print_overlap(T)
    if overlap_only: return T
    return write_backtest(sig)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--overlap-only", action="store_true", help="signals and overlap tables only (no P&L)")
    a = ap.parse_args()
    main(a.overlap_only)

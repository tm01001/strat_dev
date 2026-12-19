"""
smiles.py - daily Deribit option smiles from trade history (Step 1).

Per coin and day D (snapshot time 08:00 UTC):
  1. Trades 06:00-10:00 UTC; if too sparse (fewer than 2 expiries with >= 5 strikes), widen to 00:00-10:00, then to
     the whole day 00:00-24:00 (the last widening uses trades after 08:00: flagged `window='00-24'`).
  2. Per trade: forward implied from Deribit's own trade iv and price (inverse: p_coin = Black(F,K,T,iv)/F;
     linear SOL_USDC: p_usd = Black(F,K,T,iv)); per expiry F = amount-weighted median over near-ATM trades.
  3. Drop expiries < 2 days (with lv_touch's butterfly grid on k in [-2, 2], 1-day slices cannot be fitted: 1% of
     fits had RMSE > 12 vol pts, nearly all 1-day), deep-ITM trades (|Black delta| > 0.8), sub-tick prices (premium < 2.5e-4 F), ivs
     outside 1-400%, and per-strike outliers (> max(5 vol pts, 3 MAD) from the strike's median).
  4. Size-weight by strike: amount-weighted mean iv per strike; SVI weights sqrt(amount), capped at 4x the mean.
  5. Raw SVI per expiry, same objective as lv_touch.fit_svi (fit error / mean(w)^2 + 1e3 x butterfly penalty
     + 1e3 x Lee-wing penalty), minimised by bounded least squares from several starts (incl. yesterday's fit).
     >= 5 strikes: full SVI; 3-4 strikes: reduced SVI (m = 0, sigma fixed), flagged. Strike points with residual
     > max(3 pts, 4 x RMSE) are dropped and the expiry refitted once.
  6. Quality per day (day_quality): judged on the 3-120 day expiries. 'good': >= 2 full fits, RMSE <= 2.5 vol pts,
     the expiry nearest 30 days covers z = k / (ATM vol sqrt(T)) in [-1, +1]; 'thin': >= 1 full fit within 60 days with
     RMSE <= 5 pts (usable, lower confidence); 'unusable': not traded in the backtests.
Interpolation: total variance linear in T at fixed k = ln(K/F) between fitted expiries (after enforcing w increasing
in T on a k grid); before the first / after the last expiry the nearest slice is scaled flat (w ~ T): EXTRAPOLATED.

Usage
  python3 model/smiles.py fetch BTC [START] [END]     # download (cached under data/raw/deribit)
  python3 model/smiles.py fit BTC [START] [END]       # fit -> data/smiles/BTC.parquet (+ BTC_points.parquet)
"""
import math, os, sys
from datetime import date, datetime, timedelta, timezone
import numpy as np
import pandas as pd
from scipy.optimize import least_squares, brentq
from scipy.stats import norm

HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE); sys.path.insert(0, ROOT)
from lv_touch import svi, density_g, YEAR          # noqa: E402

OUT = os.path.join(ROOT, "data", "smiles")
H = 3600000
WINDOWS = {"06-10": [(6, 10)], "00-10": [(0, 6), (6, 10)], "00-24": [(0, 6), (6, 10), (10, 24)]}
GRID = np.linspace(-2.0, 2.0, 201)
MIN_T_DAYS, MIN_FULL, MIN_REDUCED, MAX_RMSE_SURFACE = 2.0, 5, 3, 5.0
# history.deribit.com (free) serves option trades from 2024-11-21 onwards (checked 18 Dec 2026)
DEFAULT_START = {"BTC": date(2024, 11, 21), "ETH": date(2024, 11, 21), "SOL": date(2024, 11, 21)}


# ---------------------------------------------------------------- Black, vectorised
def black_unit(kappa, v, cp_call):
    """Black price in units of F for strike K = kappa F, total stdev v."""
    d1 = (-np.log(kappa) + 0.5 * v * v) / v; d2 = d1 - v
    return np.where(cp_call, norm.cdf(d1) - kappa * norm.cdf(d2), kappa * norm.cdf(-d2) - norm.cdf(-d1))


def implied_forward(p, K, T, iv, call, unit, S):
    """Forward consistent with a trade's price and Deribit iv. p in coin (unit='coin') or USD (unit='usd')."""
    v = iv * math.sqrt(T)
    if unit == "coin":
        f = lambda F: float(black_unit(np.array(K / F), v, call)) - p
    else:
        f = lambda F: F * float(black_unit(np.array(K / F), v, call)) - p
    try: return brentq(f, 0.7 * S, 1.4 * S, xtol=1e-6 * S)
    except ValueError: return None


# ---------------------------------------------------------------- SVI fit (lv_touch objective)
def svi_objective_terms(p, k, w_mkt, wts):
    a, b, rho, m, sig = p
    w, _, _ = svi(k, p); wg, _, _ = svi(GRID, p)
    fit = np.sqrt(wts) * (w - w_mkt) / np.mean(w_mkt)
    but = math.sqrt(1e3) * np.minimum(density_g(GRID, p), 0.0)
    lee = math.sqrt(1e3) * max(0.0, b * (1 + abs(rho)) - 1.99)
    pos = 1e3 * np.minimum(wg - 1e-8, 0.0)
    return np.concatenate([fit, but, [lee], pos])


def svi_objective(p, k, w_mkt, wts):
    return float(np.sum(svi_objective_terms(p, k, w_mkt, wts) ** 2))


def fit_svi_ls(k, w_mkt, wts=None, warm=None, reduced=None):
    """Minimise lv_touch's SVI objective with bounded least squares from several starts.
    reduced=(m, sig): fit a, b, rho only. Returns (params, objective)."""
    k = np.asarray(k, float); w_mkt = np.asarray(w_mkt, float)
    wts = np.ones_like(k) if wts is None else np.asarray(wts, float)
    wmin, wmax = float(w_mkt.min()), float(w_mkt.max())
    if reduced is not None:
        m0, s0 = reduced
        fun = lambda q: svi_objective_terms([q[0], q[1], q[2], m0, s0], k, w_mkt, wts)
        lb, ub = [-2.0, 1e-6, -0.99], [wmax * 2 + 1e-3, 5.0, 0.99]
        starts = [[wmin * 0.8, 0.1, r] for r in (-0.4, 0.0, 0.3)]
        if warm is not None: starts.insert(0, list(warm[:3]))
        best = None
        for q0 in starts:
            q0 = np.clip(q0, np.array(lb) + 1e-9, np.array(ub) - 1e-9)
            try: r = least_squares(fun, q0, bounds=(lb, ub), method="trf", max_nfev=400)
            except ValueError: continue
            if best is None or r.cost < best.cost: best = r
        p = np.array([best.x[0], best.x[1], best.x[2], m0, s0])
        return p, svi_objective(p, k, w_mkt, wts)
    fun = lambda q: svi_objective_terms(q, k, w_mkt, wts)
    span = max(0.05, float(k.max() - k.min()))
    lb = [-2.0, 1e-6, -0.995, float(k.min()) - span, 1e-4]
    ub = [wmax * 2 + 1e-3, 5.0, 0.995, float(k.max()) + span, 3.0]
    if warm is None:
        starts = [[max(wmin * 0.5, 1e-5), 0.1, r0, 0.0, s0] for r0 in (-0.5, -0.1, 0.3) for s0 in (0.05, 0.2, 0.6)]
    else:                                   # warm start (yesterday's fit of the same expiry) plus three generic starts
        starts = [list(warm)] + [[max(wmin * 0.5, 1e-5), 0.1, r0, 0.0, s0] for r0, s0 in ((-0.5, 0.2), (0.0, 0.05), (-0.1, 0.6))]
    best = None
    for q0 in starts:
        q0 = np.clip(np.asarray(q0, float), np.array(lb) + 1e-9, np.array(ub) - 1e-9)
        try: r = least_squares(fun, q0, bounds=(lb, ub), method="trf", max_nfev=600, x_scale="jac")
        except ValueError: continue
        if best is None or r.cost < best.cost: best = r
    return best.x, float(2 * best.cost)


# ---------------------------------------------------------------- trades -> strike points
def strike_points(trades, t0_ms, unit):
    """Filter trades and aggregate to per-expiry, per-strike size-weighted ivs. Returns (points DataFrame, forwards dict)."""
    sys.path.insert(0, ROOT)
    from data_sources.deribit import parse_instrument
    rows = []
    for t in trades:
        pi = parse_instrument(t["instrument_name"])
        if pi is None or t.get("iv") is None: continue
        exp, K, cp = pi
        T = (exp.timestamp() * 1000 - t0_ms) / 1000 / YEAR
        if T * 365 < MIN_T_DAYS: continue
        rows.append((int(exp.timestamp() * 1000), T, K, cp == "C", float(t["price"]), float(t["amount"]), float(t["iv"]) / 100,
                     float(t["index_price"]), t.get("underlying_price"), t["timestamp"]))
    if not rows: return pd.DataFrame(), {}
    df = pd.DataFrame(rows, columns=["expiry", "T", "K", "call", "price", "amount", "iv", "S", "und", "ts"])
    df = df[(df.iv > 0.01) & (df.iv < 4.0) & (df.amount > 0)]
    fwd = {}
    pts = []
    for exp, g in df.groupby("expiry"):
        T = float(g["T"].median()); S = float(g["S"].median())
        # forward: Deribit's underlying if present, else implied from price + iv of near-ATM trades
        if g["und"].notna().any():
            F = float(g["und"].dropna().median()); fsrc = "underlying"
        else:
            near = g[np.abs(np.log(g.K / g.S)) < np.maximum(0.05, 0.6 * g.iv * math.sqrt(T))].nlargest(40, "amount")
            Fs, ws = [], []
            for r in near.itertuples():
                Fi = implied_forward(r.price, r.K, r.T, r.iv, r.call, unit, r.S)
                if Fi is not None: Fs.append(Fi / r.S); ws.append(r.amount)
            if len(Fs) >= 2:
                o = np.argsort(Fs); c = np.cumsum(np.array(ws)[o]); F = S * float(np.array(Fs)[o][np.searchsorted(c, c[-1] / 2)]); fsrc = "implied"
            else:
                F = None; fsrc = None
        fwd[exp] = (F, fsrc, T, S)
        if F is None: continue
        g = g.copy(); g["k"] = np.log(g.K / F); v = g.iv * np.sqrt(T)
        d1 = (-g.k + 0.5 * v * v) / v
        delta = np.where(g.call, norm.cdf(d1), norm.cdf(d1) - 1)
        prem_units = g.price / (1.0 if unit == "coin" else F)          # premium in units of F
        g = g[(np.abs(delta) <= 0.8) & (prem_units >= 2.5e-4)]
        if g.empty: continue
        # per-strike outliers
        keep = np.ones(len(g), bool)
        for K, gi in g.groupby("K"):
            if len(gi) < 3: continue
            med = np.median(gi.iv); mad = 1.4826 * np.median(np.abs(gi.iv - med))
            bad = np.abs(gi.iv - med) > max(0.05, 3 * mad)
            keep[np.isin(g.index, gi.index[bad])] = False
        g = g[keep]
        for K, gi in g.groupby("K"):
            a = gi.amount.to_numpy()
            pts.append(dict(expiry=exp, T=T, F=F, S=S, K=K, k=math.log(K / F), iv=float(np.sum(a * gi.iv) / a.sum()),
                            amount=float(a.sum()), n=len(gi)))
    return pd.DataFrame(pts), fwd


def n_good_expiries(pts):
    if pts is None or pts.empty: return 0
    return int((pts.groupby("expiry").K.nunique() >= MIN_FULL).sum())


# ---------------------------------------------------------------- fit one day
def fit_day(pts, warm=None):
    """Fit SVI per expiry from strike points. warm: {expiry: params}. Returns list of dict rows."""
    out = []
    if pts is None or pts.empty: return out
    for exp, g in pts.groupby("expiry"):
        g = g.sort_values("K"); n = len(g)
        if n < MIN_REDUCED: continue
        T = float(g["T"].iloc[0]); k = g.k.to_numpy(); ivs = g.iv.to_numpy(); w = ivs ** 2 * T
        wt = np.sqrt(g.amount.to_numpy()); wt = np.minimum(wt / wt.mean(), 4.0); wt = wt / wt.mean()
        full = n >= MIN_FULL
        red = None if full else (0.0, max(0.05, 0.5 * float(np.median(ivs)) * math.sqrt(T)))
        wp = (warm or {}).get(exp)
        p, obj = fit_svi_ls(k, w, wt, warm=wp, reduced=red)
        fitted = np.sqrt(np.maximum(svi(k, p)[0], 1e-10) / T)
        res = (fitted - ivs) * 100; rmse = float(np.sqrt(np.mean(res ** 2)))
        dropped = 0
        if full and n > MIN_FULL:
            bad = np.abs(res) > max(3.0, 4 * rmse)
            if bad.any() and (n - bad.sum()) >= MIN_FULL:
                k, ivs, w, wt = k[~bad], ivs[~bad], w[~bad], wt[~bad]; dropped = int(bad.sum())
                p, obj = fit_svi_ls(k, w, wt / wt.mean(), warm=p)
                fitted = np.sqrt(np.maximum(svi(k, p)[0], 1e-10) / T)
                res = (fitted - ivs) * 100; rmse = float(np.sqrt(np.mean(res ** 2)))
        atm = math.sqrt(max(svi(0.0, p)[0], 1e-10) / T)
        z = k / (atm * math.sqrt(T))
        kr = max(0.3, 6 * atm * math.sqrt(T)); gk = np.linspace(-kr, kr, 121)
        g_min = float(np.min(density_g(gk, p))); but_ok = g_min >= -1e-3       # density check on |k| <= max(0.3, 6 sd)
        out.append(dict(expiry=int(exp), T=T, F=float(g.F.iloc[0]), S=float(g.S.iloc[0]), a=p[0], b=p[1], rho=p[2], m=p[3], sig=p[4],
                        fit="full" if full else "reduced", n_strikes=int(len(k)), n_dropped=dropped, n_trades=int(g.n.sum()),
                        amount=float(g.amount.sum()), rmse_pts=rmse, k_min=float(k.min()), k_max=float(k.max()),
                        z_min=float(z.min()), z_max=float(z.max()), atm_iv=atm * 100, butterfly_ok=but_ok, g_min=g_min, objective=obj))
    return out


# ---------------------------------------------------------------- surface / interpolation
class Surface:
    """Fitted expiries for one day -> total variance at any (k, T). Expiries with fit RMSE > 5 vol pts are left out."""

    def __init__(self, rows):
        rows = sorted([r for r in rows if r["fit"] in ("full", "reduced") and r["rmse_pts"] <= MAX_RMSE_SURFACE], key=lambda r: r["T"])
        # prefer full fits; keep a reduced one only if no full fit lies within 2 days of it
        fulls = [r for r in rows if r["fit"] == "full"]
        keep = list(fulls)
        for r in rows:
            if r["fit"] == "reduced" and all(abs(r["T"] - f["T"]) * 365 > 2 for f in fulls): keep.append(r)
        self.rows = sorted(keep, key=lambda r: r["T"])
        self.Ts = np.array([r["T"] for r in self.rows])
        self.P = [np.array([r["a"], r["b"], r["rho"], r["m"], r["sig"]]) for r in self.rows]

    def __len__(self):
        return len(self.rows)

    def _wgrid(self, k):
        W = np.array([np.maximum(svi(k, p)[0], 1e-10) for p in self.P])
        return np.maximum.accumulate(W, axis=0)              # no calendar arbitrage on the grid

    def w(self, k, T):
        """Total variance at log-moneyness k (array) for maturity T. Returns (w, how) with how in
        {'interpolated', 'extrapolated-short', 'extrapolated-long', 'exact'}."""
        k = np.atleast_1d(np.asarray(k, float)); Ts = self.Ts
        W = self._wgrid(k)
        if T <= Ts[0]: return W[0] * T / Ts[0], ("exact" if abs(T - Ts[0]) < 1e-9 else "extrapolated-short")
        if T >= Ts[-1]: return W[-1] * T / Ts[-1], ("exact" if abs(T - Ts[-1]) < 1e-9 else "extrapolated-long")
        j = int(np.searchsorted(Ts, T)); lam = (T - Ts[j - 1]) / (Ts[j] - Ts[j - 1])
        return (1 - lam) * W[j - 1] + lam * W[j], "interpolated"

    def atm_vol(self, T):
        w, how = self.w(np.array([0.0]), T)
        return math.sqrt(float(w[0]) / T), how

    def slice_params(self, T, warm=None):
        """SVI params for maturity T, for lv_touch's PDE. Exact SVI when extrapolating (scaled slice);
        otherwise an SVI fitted to the interpolated total variance on a k grid. Returns (params, how, refit_rmse_pts)."""
        Ts = self.Ts
        if T <= Ts[0] or T >= Ts[-1]:
            p = self.P[0].copy() if T <= Ts[0] else self.P[-1].copy()
            lam = T / (Ts[0] if T <= Ts[0] else Ts[-1]); p[0] *= lam; p[1] *= lam
            how = "extrapolated-short" if T < Ts[0] - 1e-9 else "extrapolated-long" if T > Ts[-1] + 1e-9 else "exact"
            return p, how, 0.0
        atm, _ = self.atm_vol(T)
        kmax = float(np.clip(max(4.5 * atm * math.sqrt(T), 0.35), 0.35, 1.5))
        k = np.linspace(-kmax, kmax, 41)
        w, how = self.w(k, T)
        j = int(np.searchsorted(Ts, T))
        if warm is None:
            lam = (T - Ts[j - 1]) / (Ts[j] - Ts[j - 1])
            warm = (1 - lam) * self.P[j - 1] + lam * self.P[j]
        p, _ = fit_svi_ls(k, w, None, warm=warm)
        err = (np.sqrt(np.maximum(svi(k, p)[0], 1e-10) / T) - np.sqrt(w / T)) * 100
        return p, how, float(np.sqrt(np.mean(err ** 2)))


def day_quality(rows):
    """Day-level quality from per-expiry fit rows, judged on the maturities that price month-end touches (3-120 days).
    good: >= 2 full fits in 3-120 d, all with RMSE <= 2.5 vol pts, and the expiry nearest 30 d covers z in [-1, +1];
    thin: usable but not good (>= 1 full fit within 60 days, RMSE <= 5 pts); unusable: anything else (not traded)."""
    if not rows: return dict(quality="unusable", n_expiries=0, n_full=0, n_strikes=0, max_rmse=None, z_min30=None, z_max30=None)
    rel = [r for r in rows if 3 <= r["T"] * 365 <= 120 and r["fit"] == "full"]
    near = min(rows, key=lambda r: abs(r["T"] * 365 - 30))
    full60 = [r for r in rows if r["fit"] == "full" and r["T"] * 365 <= 60 and r["rmse_pts"] <= 5]
    good = (len(rel) >= 2 and max(r["rmse_pts"] for r in rel) <= 2.5 and near["z_min"] <= -1 and near["z_max"] >= 1)
    q = "good" if good else "thin" if full60 else "unusable"
    return dict(quality=q, n_expiries=len(rows), n_full=sum(r["fit"] == "full" for r in rows), n_strikes=int(sum(r["n_strikes"] for r in rows)),
                max_rmse=float(max(r["rmse_pts"] for r in rel)) if rel else None, z_min30=near["z_min"], z_max30=near["z_max"])


# ---------------------------------------------------------------- pipeline
def day_t0(d):
    return int(datetime(d.year, d.month, d.day, 8, tzinfo=timezone.utc).timestamp() * 1000)


def day_trades(coin, d, window):
    from data_sources import deribit
    base = day_t0(d) - 8 * H; out = []
    for a, b in WINDOWS[window]:
        out += deribit.trades(coin, base + a * H, base + b * H)
    return out


def choose_window(coin, d, unit):
    """Fetch (cached) and pick the narrowest window with >= 2 expiries of >= 5 strikes."""
    t0 = day_t0(d)
    for win in ("06-10", "00-10", "00-24"):
        pts, fwd = strike_points(day_trades(coin, d, win), t0, unit)
        if n_good_expiries(pts) >= 2: return win, pts
    return win, pts


def fetch(coin, start, end, log_every=30):
    from data_sources.deribit import COINS
    unit = COINS[coin]["unit"]; d = start; n = 0; wins = {}
    while d <= end:
        win, pts = choose_window(coin, d, unit)
        wins[win] = wins.get(win, 0) + 1; n += 1
        if n % log_every == 0: print(coin, d, "windows so far", wins, flush=True)
        d += timedelta(days=1)
    return wins


CHUNK_VERSION = "v3"     # bump when the fit changes, so cached chunks are recomputed


def _chunk_cache(coin, days):
    return os.path.join(ROOT, "data", "raw", "smile_chunks", coin, f"{CHUNK_VERSION}_{days[0]}_{days[-1]}.pkl")


def _fit_chunk(args):
    """Fit a run of consecutive days (warm-starting each day from the previous one). Cached under data/raw/ so an
    interrupted run resumes where it stopped."""
    import pickle
    coin, days, unit = args
    cp = _chunk_cache(coin, days)
    if os.path.exists(cp):
        with open(cp, "rb") as fh: return pickle.load(fh)
    res = _fit_chunk_compute(coin, days, unit)
    os.makedirs(os.path.dirname(cp), exist_ok=True)
    with open(cp + ".tmp", "wb") as fh: pickle.dump(res, fh)
    os.replace(cp + ".tmp", cp)
    return res


def _fit_chunk_compute(coin, days, unit):
    rows, prow, warm = [], [], {}
    for d in days:
        win, pts = choose_window(coin, d, unit)
        fits = fit_day(pts, warm)
        warm = {r["expiry"]: np.array([r["a"], r["b"], r["rho"], r["m"], r["sig"]]) for r in fits}
        q = day_quality(fits)
        atm30 = how30 = None
        if fits:
            s = Surface(fits)
            if len(s):
                v, how30 = s.atm_vol(30 / 365); atm30 = v * 100
        for r in fits:
            rows.append(dict(date=d.isoformat(), window=win, **r, **{f"day_{k}": v for k, v in q.items()}, atm30_iv=atm30, atm30_how=how30))
        if not fits:
            rows.append(dict(date=d.isoformat(), window=win, fit="none", **{f"day_{k}": v for k, v in q.items()}, atm30_iv=None, atm30_how=None))
        if pts is not None and not pts.empty:
            pp = pts.copy(); pp.insert(0, "date", d.isoformat()); prow.append(pp)
    return rows, prow


def fit(coin, start, end, workers=4):
    from multiprocessing import Pool
    from data_sources.deribit import COINS
    unit = COINS[coin]["unit"]
    days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    chunks, step = [], 31
    for i in range(0, len(days), step): chunks.append((coin, days[i:i + step], unit))
    rows, pts = [], []
    with Pool(workers) as pool:
        for i, (r, p) in enumerate(pool.imap(_fit_chunk, chunks)):
            rows += r; pts += p
            if i % 6 == 0: print(coin, "fitted through", chunks[i][1][-1], flush=True)
    df = pd.DataFrame(rows)
    os.makedirs(OUT, exist_ok=True)
    df.to_parquet(os.path.join(OUT, f"{coin}.parquet"), index=False)
    if pts: pd.concat(pts).to_parquet(os.path.join(OUT, f"{coin}_points.parquet"), index=False)
    return df


def load(coin):
    return pd.read_parquet(os.path.join(OUT, f"{coin}.parquet"))


def surfaces(df):
    """date string -> (Surface, day row) from a smiles DataFrame."""
    out = {}
    for d, g in df[df.fit != "none"].groupby("date"):
        rows = g.to_dict("records"); s = Surface(rows)
        if len(s): out[d] = (s, rows[0])
    return out


def coverage(df):
    """Coverage summary per year and quality."""
    day = df.groupby("date").agg(quality=("day_quality", "first"), window=("window", "first"), n_full=("day_n_full", "first"),
                                 n_strikes=("day_n_strikes", "first"), max_rmse=("day_max_rmse", "first"), atm30=("atm30_iv", "first")).reset_index()
    day["year"] = day.date.str[:4]
    tab = day.pivot_table(index="year", columns="quality", values="date", aggfunc="count", fill_value=0)
    return day, tab


if __name__ == "__main__":
    cmd, coin = sys.argv[1], sys.argv[2].upper()
    start = date.fromisoformat(sys.argv[3]) if len(sys.argv) > 3 else DEFAULT_START[coin]
    end = date.fromisoformat(sys.argv[4]) if len(sys.argv) > 4 else datetime.now(timezone.utc).date() - timedelta(days=1)
    if cmd == "fetch":
        print(fetch(coin, start, end))
    elif cmd == "fit":
        df = fit(coin, start, end)
        day, tab = coverage(df)
        print(tab); print(day.describe())

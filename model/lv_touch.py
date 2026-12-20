"""
lv_touch.py - local-vol fair values for Polymarket crypto touch markets (BTC, ETH, SOL), off Deribit's smile.

Pipeline
  1. Deribit option chain for one expiry -> OTM mark / bid / ask implied vols.
  2. Raw SVI fit of total variance w(k), k = ln(K/F), with a butterfly (density) penalty.
  3. Dupire local vol, assuming w(k, t) = (t / T_exp) * w(k)  (smile shape fixed in time).
  4. Crank-Nicolson PDE (Rannacher start) for one-touch "reach" (up) and "dip" (down)
     options, continuously monitored, zero rates, spot = forward.
  5. Greeks by grid / time-slice / smile bump; bid- and ask-smile fits give a band.
  6. Each Polymarket market and side (buy YES at ask, buy NO at 1 - bid) is scored on
     edge net of taker fee, edge per unit of payoff risk and theta carry per capital.
  7. Selling touches (buying NO): two hurdles. Market hurdle: YES bid >= local-vol fair.
     View hurdle: YES bid - q_view - taker fee - wick allowance > 0, where q_view prices the
     touch on the Deribit surface scaled to a realised-vol view (skew kept: SVI a and b times
     (view / ATM)^2), and the wick allowance is |delta per 1%| x an assumed single-venue wick
     (% of spot). Ranked by return on capital per day; fragility = edge at view + 10 vols.

Usage
  python3 lv_touch.py snapshot.json out_dir        # offline, from a saved snapshot
  python3 lv_touch.py --live ASSET out_dir [VIEW]  # pulls Deribit + Polymarket (needs network)
  Snapshot fields: asset (BTC/ETH/SOL), price_unit ("coin" for BTC/ETH inverse options,
  "usd" for SOL_USDC linear options), view_vol_pct, wick_pct.

Not modelled: Binance spot vs Deribit index basis, single-venue 1-minute wicks, drift,
jumps beyond what the smile implies, and the gap between the Polymarket window end and the
Deribit expiry (handled only by stopping the PDE at the window end).
"""
import json, math, os, re, sys
from datetime import datetime, timezone
import numpy as np
from scipy.optimize import minimize, brentq
from scipy.stats import norm
from scipy.linalg import lapack
_gtsv = lapack.get_lapack_funcs("gtsv", dtype=np.float64)    # tridiagonal solve without solve_banded's per-call checks

YEAR = 365.0 * 86400.0

# ---------------------------------------------------------------- Black-76 (units of F)
def black(F, K, T, s, cp):
    v = s * math.sqrt(T); d1 = (math.log(F / K) + 0.5 * v * v) / v; d2 = d1 - v
    return F * norm.cdf(d1) - K * norm.cdf(d2) if cp == "C" else K * norm.cdf(-d2) - F * norm.cdf(-d1)

def implied_vol(price, F, K, T, cp):
    intrinsic = max(F - K, 0.0) if cp == "C" else max(K - F, 0.0)
    if price <= intrinsic + 1e-12: return None
    try: return brentq(lambda s: black(F, K, T, s, cp) - price, 1e-3, 6.0)
    except ValueError: return None

# ---------------------------------------------------------------- SVI
def svi(k, p):
    a, b, rho, m, sig = p
    d = k - m; r = np.sqrt(d * d + sig * sig)
    w = a + b * (rho * d + r); w1 = b * (rho + d / r); w2 = b * sig * sig / r ** 3
    return w, w1, w2

def density_g(k, p, sv=None):
    w, w1, w2 = svi(k, p) if sv is None else sv
    return (1 - k * w1 / (2 * w)) ** 2 - (w1 ** 2 / 4) * (1 / w + 0.25) + w2 / 2

def fit_svi(k, w_mkt, wts=None):
    k = np.asarray(k, float); w_mkt = np.asarray(w_mkt, float)
    wts = np.ones_like(k) if wts is None else np.asarray(wts, float)
    grid = np.linspace(-2.0, 2.0, 401)
    def obj(p):
        a, b, rho, m, sig = p
        if b <= 0 or sig <= 1e-4 or abs(rho) >= 0.999: return 1e6
        w, _, _ = svi(k, p); sg = svi(grid, p)
        if np.any(sg[0] <= 0): return 1e6
        pen = np.sum(np.minimum(density_g(grid, p, sg), 0.0) ** 2) * 1e3
        lee = max(0.0, b * (1 + abs(rho)) - 1.99) ** 2 * 1e3
        return float(np.sum(wts * (w - w_mkt) ** 2) / np.mean(w_mkt) ** 2 + pen + lee)
    best = None
    for rho0 in (-0.5, -0.2, 0.0, 0.2):
        for sig0 in (0.05, 0.15, 0.3):
            p0 = [max(w_mkt.min() * 0.5, 1e-4), 0.1, rho0, 0.0, sig0]
            r = minimize(obj, p0, method="Nelder-Mead", options=dict(maxiter=20000, xatol=1e-10, fatol=1e-14))
            if best is None or r.fun < best.fun: best = r
    return best.x

# ---------------------------------------------------------------- Dupire local vol
def local_var(x, t, p, Texp, sv=None):
    """Local variance at log-moneyness x and time t, for w(k,t) = (t/Texp) w(k). sv: svi(x, p), when already known
    (the PDEs reuse it for every time step on a fixed grid)."""
    wT, w1T, w2T = svi(x, p) if sv is None else sv
    f = max(t, 1e-8) / Texp
    w, w1, w2 = f * wT, f * w1T, f * w2T
    den = 1 - x * w1 / w + 0.25 * (-0.25 - 1 / w + x * x / (w * w)) * w1 * w1 + 0.5 * w2
    return np.clip((wT / Texp) / np.maximum(den, 0.05), 0.01, 16.0)

# ---------------------------------------------------------------- PDE
def _tridiag(c, al, be, ga, rhs, V):
    """Solve (I - c A) V_new = rhs with A's rows (al, be, ga) on the interior and identity rows at both ends, whose
    right-hand side is the old boundary value (Dirichlet)."""
    nx = len(rhs)
    d = np.ones(nx); d[1:-1] = 1 - c * be[1:-1]
    du = np.zeros(nx - 1); du[1:] = -c * ga[1:-1]
    dl = np.zeros(nx - 1); dl[:-1] = -c * al[1:-1]
    rhs[0] = V[0]; rhs[-1] = V[-1]
    out = _gtsv(dl, d, du, rhs)
    if out[-1] != 0: raise np.linalg.LinAlgError(f"gtsv failed: info={out[-1]}")
    return out[3]


def touch_pde(b, up, p, Texp, T, nx=500, steps_per_day=96, t_report=1 / 365.0):
    """One-touch paying 1 when x = ln(S/F) first reaches b before T. Returns grid x,
    values at t=0 and at t=t_report (spot unchanged), for theta."""
    sig_max = math.sqrt(float(np.max(local_var(np.linspace(-1.5, 1.5, 61), Texp, p, Texp))))
    L = max(6.0 * min(sig_max, 1.6) * math.sqrt(T), abs(b) + 0.4)
    if up: x = np.linspace(b - L, b, nx)
    else:  x = np.linspace(b, b + L, nx)
    dx = x[1] - x[0]; sx = svi(x, p)
    nt = max(int(math.ceil(T * 365 * steps_per_day)), 50); dt = T / nt
    V = np.zeros(nx); V[-1 if up else 0] = 1.0
    V_report = None; t = T
    for n in range(nt):
        t_new = t - dt
        theta = 1.0 if n < 4 else 0.5           # Rannacher: 4 implicit steps first
        if n < 4: sub = [(t, t - dt / 2), (t - dt / 2, t_new)]
        else: sub = [(t, t_new)]
        for (ta, tb) in sub:
            h = ta - tb; tm = 0.5 * (ta + tb)
            s2 = local_var(x, tm, p, Texp, sx)
            al = 0.5 * s2 / dx ** 2 + 0.25 * s2 / dx   # coeff on V[j-1]
            ga = 0.5 * s2 / dx ** 2 - 0.25 * s2 / dx   # coeff on V[j+1]
            be = -s2 / dx ** 2                          # coeff on V[j]
            th = theta if n < 4 else 0.5
            # (I - th h A) V_new = (I + (1-th) h A) V_old
            rhs = V.copy()
            rhs[1:-1] = V[1:-1] + (1 - th) * h * (al[1:-1] * V[:-2] + be[1:-1] * V[1:-1] + ga[1:-1] * V[2:])
            V = _tridiag(th * h, al, be, ga, rhs, V)    # Dirichlet ends (barrier = 1, far = 0)
        t = t_new
        if V_report is None and t <= t_report + 1e-12: V_report = V.copy()
    if V_report is None: V_report = V.copy()
    return x, V, V_report

def european_pde(K_over_F, cp, p, Texp, nx=1200, steps_per_day=96):
    """Vanilla under the local-vol surface, in units of F, to check the calibration."""
    L = 2.5; x = np.linspace(-L, L, nx); dx = x[1] - x[0]
    S = np.exp(x); V = np.maximum(S - K_over_F, 0) if cp == "C" else np.maximum(K_over_F - S, 0)
    nt = int(math.ceil(Texp * 365 * steps_per_day)); dt = Texp / nt; t = Texp; sx = svi(x, p)
    for n in range(nt):
        th = 1.0 if n < 4 else 0.5
        tm = t - dt / 2; s2 = local_var(x, tm, p, Texp, sx)
        al = 0.5 * s2 / dx ** 2 + 0.25 * s2 / dx; ga = 0.5 * s2 / dx ** 2 - 0.25 * s2 / dx; be = -s2 / dx ** 2
        rhs = V.copy(); rhs[1:-1] = V[1:-1] + (1 - th) * dt * (al[1:-1] * V[:-2] + be[1:-1] * V[1:-1] + ga[1:-1] * V[2:])
        V = _tridiag(th * dt, al, be, ga, rhs, V); t -= dt
    return float(np.interp(0.0, x, V))

def value_at(x, V, x0):
    return float(np.interp(x0, x, V)) if x[0] <= x0 <= x[-1] else (1.0 if V[0] == 1.0 or V[-1] == 1.0 else 0.0)

# ---------------------------------------------------------------- flat-vol reference
def ot_flat(F, B, s, T, up):
    v = s * math.sqrt(T); d1 = (math.log(F / B) + 0.5 * v * v) / v; d2 = d1 - v
    return norm.cdf(d2) + (F / B) * norm.cdf(d1) if up else norm.cdf(-d2) + (F / B) * norm.cdf(-d1)

def touch_implied_vol(F, B, price, T, up):
    try: return brentq(lambda s: ot_flat(F, B, s, T, up) - price, 0.01, 8.0)
    except ValueError: return None

# ---------------------------------------------------------------- main run
def fmt_level(B):
    if B >= 10000: return f"${B/1000:g}k"
    if B >= 1000: return f"${B:,.0f}"
    return f"${B:g}"

def run(snap, out_dir, src_text, max_steps=None):
    """Price one snapshot. out_dir=None: return results without writing JSON. max_steps caps PDE time steps per solve
    (default: 96 per day, uncapped), so long windows (yearly ladders) stay fast."""
    if out_dir: os.makedirs(out_dir, exist_ok=True)
    asof = datetime.fromisoformat(snap["asof_utc"].replace("Z", "+00:00"))
    wend = datetime.fromisoformat(snap["window_end_utc"].replace("Z", "+00:00"))
    dexp = datetime.fromisoformat(snap["deribit_expiry_utc"].replace("Z", "+00:00"))
    T = (wend - asof).total_seconds() / YEAR; Texp = (dexp - asof).total_seconds() / YEAR
    F = float(snap["forward"]); fee_rate = float(snap.get("taker_fee_rate", 0.01))
    asset = snap.get("asset", "BTC")
    conv = F if snap.get("price_unit", "coin") == "coin" else 1.0   # inverse (coin) vs linear (USD) option prices
    def spd(years):                                                 # steps per day under the max_steps cap
        days = max(years * 365, 1e-9)
        return 96 if max_steps is None or days * 96 <= max_steps else max(2, int(max_steps / days))

    # --- smile: mark vols plus bid/ask vols implied from OTM prices
    K = np.array([r[0] for r in snap["deribit_otm"]], float)
    mark = np.array([r[2] for r in snap["deribit_otm"]]) / 100
    bidv, askv = [], []
    for Kx, cp, mv, bp, ap in snap["deribit_otm"]:
        bidv.append(implied_vol(bp * conv, F, Kx, Texp, cp)); askv.append(implied_vol(ap * conv, F, Kx, Texp, cp))
    bidv = np.array([b if b else m * 0.97 for b, m in zip(bidv, mark)])
    askv = np.array([a if a else m * 1.03 for a, m in zip(askv, mark)])
    kk = np.log(K / F)
    fits = {name: fit_svi(kk, v ** 2 * Texp) for name, v in (("mid", mark), ("bid", bidv), ("ask", askv), ("bump", mark + 0.01))}

    # --- calibration check: reprice each listed option under the mid local-vol surface
    calib = []
    for Kx, cp, mv, bp, ap in snap["deribit_otm"]:
        pr = european_pde(Kx / F, cp, fits["mid"], Texp, steps_per_day=spd(Texp)) * F
        iv_model = implied_vol(pr, F, Kx, Texp, cp)
        w_svi, _, _ = svi(math.log(Kx / F), fits["mid"])
        calib.append(dict(strike=Kx, type=cp, mark_iv=round(mv, 2),
                          bid_iv=round(float(bidv[list(K).index(Kx)]) * 100, 2), ask_iv=round(float(askv[list(K).index(Kx)]) * 100, 2),
                          svi_iv=round(math.sqrt(w_svi / Texp) * 100, 2),
                          lv_repriced_iv=None if iv_model is None else round(iv_model * 100, 2),
                          error_pts=None if iv_model is None else round(iv_model * 100 - mv, 2)))

    # --- smile/local-vol curves for display
    curve = []
    for Kx in np.exp(np.linspace(math.log(0.55), math.log(1.75), 101)) * F:
        x0 = math.log(Kx / F); w_, _, _ = svi(x0, fits["mid"])
        curve.append(dict(strike=round(float(Kx), 2 if F < 1000 else 0), svi_iv=round(math.sqrt(w_ / Texp) * 100, 2),
                          local_vol_mid=round(math.sqrt(float(local_var(np.array([x0]), T / 2, fits["mid"], Texp)[0])) * 100, 2)))

    # --- price every market
    rows, cache = [], {}
    for event, side, B, frm, bid, ask, liq in snap["polymarket"]:
        up = side == "reach"; b = math.log(B / F)
        key = (B, up)
        if key not in cache:
            if abs(b) > 1.2:
                cache[key] = None
            else:
                res = {}
                for name in ("mid", "bid", "ask", "bump"):
                    x, V0, V1 = touch_pde(b, up, fits[name], Texp, T, steps_per_day=spd(T))
                    res[name] = (x, V0, V1)
                cache[key] = res
        res = cache[key]; mid = 0.5 * (bid + ask)
        if res is None:
            q = qlo = qhi = 0.0; d1p = dbtc = g1 = vega = th = 0.0
        else:
            x, V0, V1 = res["mid"]
            q = value_at(x, V0, 0.0)
            qb = value_at(*res["bid"][:2], 0.0); qa = value_at(*res["ask"][:2], 0.0)
            qlo, qhi = min(qb, qa, q), max(qb, qa, q)     # band always contains the mid fit (sparse chains can push both fits one way)
            u = math.log(1.01)
            vu, vd = value_at(x, V0, u), value_at(x, V0, -u)
            d1p = (vu - vd) / 2 * 100; g1 = (vu - 2 * q + vd) * 100
            h = 1e-3; dbtc = (value_at(x, V0, h) - value_at(x, V0, -h)) / (2 * h) / F * 10000
            th = (value_at(x, V1, 0.0) - q) * 100
            vega = (value_at(*res["bump"][:2], 0.0) - q) * 100
        w_svi, _, _ = svi(b, fits["mid"])
        tiv = touch_implied_vol(F, B, mid, T, up) if 0 < mid < 1 else None
        rows.append(dict(event=event, market=f"{'Reach' if up else 'Dip'} {fmt_level(B)}", key=f"{event}|{'R' if up else 'D'}{B}",
                         side="Reach" if up else "Dip", barrier=B, counts_from=frm, distance_pct=round((B / F - 1) * 100, 1),
                         bid_c=round(bid * 100, 2), ask_c=round(ask * 100, 2), mid_c=round(mid * 100, 3), liquidity=None if liq is None else round(liq),
                         modelled=res is not None,
                         lv_fair_c=round(q * 100, 2) if res is not None else None,
                         lv_lo_c=round(qlo * 100, 2) if res is not None else None,
                         lv_hi_c=round(qhi * 100, 2) if res is not None else None,
                         mispricing_c=round((mid - q) * 100, 2) if res is not None else None,
                         touch_iv=None if tiv is None else round(tiv * 100, 1),
                         deribit_iv_at_barrier=round(math.sqrt(max(w_svi, 1e-8) / Texp) * 100, 1) if abs(b) <= 1.2 else None,
                         delta_c_1pct=round(d1p, 3) if res is not None else None,
                         delta_coin_10k=round(dbtc, 4) if res is not None else None,
                         gamma_c_1pct=round(g1, 3) if res is not None else None,
                         vega_c=round(vega, 3) if res is not None else None,
                         theta_c_day=round(th, 3) if res is not None else None))

    # --- ideas: both sides of every market
    ideas = []
    for r in rows:
        if not r["modelled"]: continue
        q, qlo, qhi = r["lv_fair_c"] / 100, r["lv_lo_c"] / 100, r["lv_hi_c"] / 100
        bid, ask, mid = r["bid_c"] / 100, r["ask_c"] / 100, r["mid_c"] / 100
        for bet in ("Buy YES", "Buy NO"):
            if bet == "Buy YES":
                pay = ask; fair, worst = q, qlo; th = r["theta_c_day"]; dl = r["delta_coin_10k"]
            else:
                pay = 1 - bid; fair, worst = 1 - q, 1 - qhi; th = -r["theta_c_day"]; dl = -r["delta_coin_10k"]
            if pay <= 0 or pay >= 1: continue
            fee = fee_rate * pay * (1 - pay)
            edge = fair - pay - fee; robust = worst - pay - fee
            risk = math.sqrt(max(mid * (1 - mid), 1e-6))
            ideas.append(dict(id=f"{r['key']}|{'Y' if bet == 'Buy YES' else 'N'}", bet=bet, event=r["event"], market=r["market"],
                              pay_c=round(pay * 100, 2), fair_c=round(fair * 100, 2), edge_c=round(edge * 100, 2),
                              robust_edge_c=round(robust * 100, 2), edge_pct=round(edge / pay * 100, 2),
                              edge_per_risk=round(edge / risk, 3), carry_c_day=round(th, 3),
                              carry_pct_day=round(th / (pay * 100) * 100, 3), delta_coin_10k=round(dl, 4),
                              liquidity=r["liquidity"], tradeable=bool(0.003 <= mid <= 0.997)))
    ideas.sort(key=lambda d: -d["edge_per_risk"])
    for i, d in enumerate(ideas): d["rank"] = i + 1

    # --- identical contracts listed twice (same barrier and side, same window end, both untouched)
    arbs = []
    by = {}
    for r in rows: by.setdefault((r["side"], r["barrier"]), []).append(r)
    for (side, B), lst in by.items():
        for a in lst:
            for c in lst:
                if a is c: continue
                gain = c["bid_c"] - a["ask_c"] - (fee_rate * (a["ask_c"] / 100) * (1 - a["ask_c"] / 100) + fee_rate * (c["bid_c"] / 100) * (1 - c["bid_c"] / 100)) * 100
                if gain > 0:
                    outlay = 100 - (c["bid_c"] - a["ask_c"])
                    arbs.append(dict(pair=f"{side} {fmt_level(B)}", buy_yes_in=a["event"], buy_at_c=a["ask_c"], sell_yes_in=c["event"], sell_at_c=c["bid_c"],
                                     locked_c=round(gain, 2), return_pct=round(gain / outlay * 100, 2),
                                     annualised_pct=round(gain / outlay * 100 * 365 / (T * 365), 1)))

    # --- selling touches (buy NO at 1 - YES bid): market hurdle and view hurdle
    atm_w, _, _ = svi(0.0, fits["mid"]); atm_iv = math.sqrt(atm_w / Texp) * 100
    view = snap.get("view_vol_pct"); wick = float(snap.get("wick_pct", 0.0)); days = T * 365
    nosell = []
    if view:
        def scaled(vv):
            p = np.array(fits["mid"], float).copy(); lam = (vv / atm_iv) ** 2
            p[0] *= lam; p[1] *= lam
            return p
        vp = {"dn": scaled(view - 10), "mid": scaled(view), "up": scaled(view + 10)}
        qv = {}
        for r in rows:
            k = (r["barrier"], r["side"] == "Reach")
            if r["modelled"] and k not in qv:
                bb = math.log(k[0] / F)
                qv[k] = {n: value_at(*touch_pde(bb, k[1], pv, Texp, T, steps_per_day=spd(T))[:2], 0.0) for n, pv in vp.items()}
        for r in rows:
            bid = r["bid_c"] / 100
            if not r["modelled"] or bid <= 0 or not (0.003 <= r["mid_c"] / 100 <= 0.997): continue
            q = qv[(r["barrier"], r["side"] == "Reach")]
            fee = fee_rate * bid * (1 - bid); wk = abs(r["delta_c_1pct"]) * wick / 100
            ev = {n: bid - q[n] - fee - wk for n in q}
            cap = 1 - bid + fee
            pm_, pv_ = bid >= r["lv_fair_c"] / 100, ev["mid"] > 0
            nosell.append(dict(key=r["key"], market=r["market"], event=r["event"], side=r["side"], distance_pct=r["distance_pct"],
                               bid_c=r["bid_c"], fair_c=r["lv_fair_c"], market_margin_c=round(r["bid_c"] - r["lv_fair_c"], 2),
                               q_view_c=round(q["mid"] * 100, 2), q_view_dn10_c=round(q["dn"] * 100, 2), q_view_up10_c=round(q["up"] * 100, 2),
                               fee_c=round(fee * 100, 3), wick_c=round(wk * 100, 2),
                               edge_view_c=round(ev["mid"] * 100, 2), edge_dn10_c=round(ev["dn"] * 100, 2), edge_up10_c=round(ev["up"] * 100, 2),
                               capital_c=round(cap * 100, 2), ret_pct=round(ev["mid"] / cap * 100, 2),
                               ret_pct_day=round(ev["mid"] / cap * 100 / days, 3),
                               pass_market=bool(pm_), pass_view=bool(pv_), pass_both=bool(pm_ and pv_), robust=bool(ev["up"] > 0),
                               status=("Passes both" if pm_ and pv_ else "Market only" if pm_ else "View only" if pv_ else "Neither")
                                      + (", robust to +10 vols" if pm_ and pv_ and ev["up"] > 0 else ""),
                               liquidity=r["liquidity"]))
        nosell.sort(key=lambda d: (not d["pass_both"], -d["ret_pct_day"]))
        for i, d in enumerate(nosell): d["rank"] = i + 1
    snap_row = dict(asof=snap["asof_utc"], forward=F, days_left=round(T * 365, 2), deribit_expiry_days=round(Texp * 365, 2),
                    atm_iv=round(atm_iv, 2), markets=len(rows), asset=asset, view_vol_pct=view, wick_pct=wick,
                    passes_both=sum(d["pass_both"] for d in nosell),
                    calib_rmse_pts=round(float(np.sqrt(np.mean([c["error_pts"] ** 2 for c in calib if c["error_pts"] is not None]))), 2),
                    svi_mid=[round(float(v), 6) for v in fits["mid"]])
    code_meta = dict(label="lv_touch.py", value=src_text, type="code", lang="python")
    inp = dict(label="Input", value=f"Deribit {asset} 1 Jan 2027 option chain and Polymarket Gamma books, snapshot {snap['asof_utc']}")
    def dump(name, rws, extra=()):
        if not out_dir: return
        json.dump(dict(rows=rws, meta=[code_meta, inp, *extra]), open(os.path.join(out_dir, name), "w"), indent=1)
    dump("ladder.json", rows); dump("ideas.json", ideas); dump("arbs.json", arbs)
    dump("calib.json", calib); dump("smile.json", curve); dump("snapshot.json", [snap_row])
    dump("nosell.json", nosell, (dict(label="View", value=f"Realised-vol view {view}% (Deribit ATM {atm_iv:.1f}%), wick allowance {wick}% of spot"),))
    return rows, ideas, arbs, calib, snap_row, nosell

# ---------------------------------------------------------------- live fetch (needs network)
ASSETS = {"BTC": dict(currency="BTC", prefix="BTC-", unit="coin", name="bitcoin", wick=0.2),
          "ETH": dict(currency="ETH", prefix="ETH-", unit="coin", name="ethereum", wick=0.3),
          "SOL": dict(currency="USDC", prefix="SOL_USDC-", unit="usd", name="solana", wick=0.5)}

def fetch_live(asset="BTC", window_end="2027-01-01T05:00:00Z", deribit_code="1JAN27", deribit_expiry="2027-01-01T08:00:00Z",
               events=None):
    import requests
    A = ASSETS[asset]
    events = events or (("Dec 2026", f"what-price-will-{A['name']}-hit-in-december-2026"),   # check slugs on polymarket.com
                        ("Year 2026", f"what-price-will-{A['name']}-hit-before-2027"))
    D = "https://www.deribit.com/api/v2/public/"
    rows = requests.get(D + "get_book_summary_by_currency", params=dict(currency=A["currency"], kind="option"), timeout=30).json()["result"]
    rows = [r for r in rows if r["instrument_name"].startswith(f"{A['prefix']}{deribit_code}-")]
    F = float(np.median([r["underlying_price"] for r in rows]))
    otm = []
    for r in rows:
        _, _, k, cp = r["instrument_name"].split("-"); k = float(k.replace("d", "."))
        if (cp == "P" and k < F) or (cp == "C" and k >= F):
            if r.get("bid_price") and r.get("ask_price") and r.get("mark_iv"):
                otm.append([k, cp, r["mark_iv"], r["bid_price"], r["ask_price"]])
    otm.sort()
    pm = []
    for label, slug in events:
        ev = requests.get("https://gamma-api.polymarket.com/events", params=dict(slug=slug), timeout=30).json()[0]
        for m in ev["markets"]:
            if m.get("closed"): continue
            mt = re.search(r"(reach|dip to)\s+\$([\d,]+)", m["question"], re.I)
            if not mt or m.get("bestBid") is None or m.get("bestAsk") is None: continue
            side = "reach" if mt.group(1).lower() == "reach" else "dip"
            start = (m.get("startDate") or m.get("createdAt") or "")[:10]
            pm.append([label, side, float(mt.group(2).replace(",", "")), start, float(m["bestBid"]), float(m["bestAsk"]),
                       float(m.get("liquidity") or 0)])
    return dict(asof_utc=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), window_end_utc=window_end,
                deribit_expiry_utc=deribit_expiry, forward=F, deribit_otm=otm, polymarket=pm, taker_fee_rate=0.01,
                asset=asset, price_unit=A["unit"], wick_pct=A["wick"])

if __name__ == "__main__":
    src = open(os.path.abspath(__file__)).read()
    if sys.argv[1] == "--live":
        snap = fetch_live(sys.argv[2].upper()); out = sys.argv[3]
        if len(sys.argv) > 4: snap["view_vol_pct"] = float(sys.argv[4])
        os.makedirs(out, exist_ok=True)
        json.dump(snap, open(os.path.join(out, "snapshot_live.json"), "w"), indent=1)
    else:
        snap = json.load(open(sys.argv[1])); out = sys.argv[2]
    rows, ideas, arbs, calib, s, nosell = run(snap, out, src)
    print(json.dumps(s, indent=1))
    print("calibration:"); [print(c) for c in calib]
    print("top ideas:"); [print(i) for i in ideas[:15]]
    print("arbs:"); [print(a) for a in arbs]
    print("selling touches:"); [print(n) for n in nosell[:15]]

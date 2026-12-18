"""
regime_core.py - vol regimes for a short-vol / short-touch book, any Deribit-listed coin.

Same rules as regime_model.py (BTC), wrapped as a function so BTC, ETH and SOL run identically.
Inputs: daily perpetual bars (08:00 UTC), and an implied-vol series by date (DVOL where Deribit
publishes one; for SOL, which has no DVOL, a proxy that the caller builds and labels).
Per day t (no look-ahead in anything used to classify):
  RV7, RV30   close-to-close realised vol, annualised (365 days)
  PK7, PK30   Parkinson (high-low) realised vol
  HAR         realised-vol forecast: 0.6 x 7-day + 0.4 x 30-day Parkinson variance, rescaled to
              close-to-close terms with the expanding ratio of the two (needs 60 days)
  VRP         implied - forecast (vol points)
  RATIO       RV7 / RV30
  DD30, RU30  drawdown from 30-day high / rally from 30-day low
  DVOL_PCT    implied-vol percentile over the trailing year (expanding until a year exists; needs 60 days)
Regimes (first that applies): Stressed (VRP < 0 or RATIO > 1.3), Trending down (DD30 < -20%),
Trending up (RU30 > +20%), Post-shock decay (RATIO < 0.85 and DVOL_PCT > 60), Calm.
Outcomes (look-ahead, used only to judge the regimes):
  HARVEST14   implied_t - realised vol over t+1..t+14
  Touch sales one-touch +/-10%, +/-15%, 14 days, priced at the flat implied with the zero-drift
              reflection formula, settled on daily highs/lows; P&L per $1 = premium - 1{touched}
  25-delta    14-day 25-delta put and call sold at the flat implied, settled on the close 14 days
              later; P&L in % of spot
"""
import json, math, os
from datetime import datetime, timezone
import numpy as np
from scipy.stats import norm

D = 86400000
H = 14
ORDER = ["Calm", "Post-shock decay", "Trending up", "Trending down", "Stressed"]
TOUCHES = [("Reach +10%", 1.10, True), ("Reach +15%", 1.15, True), ("Dip -10%", 0.90, False), ("Dip -15%", 0.85, False)]
ann = lambda v: np.sqrt(v * 365) * 100
r2 = lambda x, n=2: None if x is None or (isinstance(x, float) and math.isnan(x)) else round(float(x), n)


def bars_from_windows(windows):
    """Join Deribit chart windows (each dict first/last/high/low/close); a window's first bar repeats the previous last."""
    ts, hi, lo, cl = [], [], [], []
    for i, s in enumerate(windows):
        for j in range(0 if i == 0 else 1, len(s["close"])):
            ts.append(s["first"] + j * D); hi.append(s["high"][j]); lo.append(s["low"][j]); cl.append(s["close"][j])
    ts, hi, lo, cl = map(np.array, (ts, hi, lo, cl))
    return ts[:-1], hi[:-1], lo[:-1], cl[:-1]          # drop today's partial bar


def roll_mean(x, w):
    out = np.full(len(x), np.nan)
    for i in range(len(x)):
        if i - w + 1 >= 0 and not np.any(np.isnan(x[i - w + 1:i + 1])): out[i] = np.mean(x[i - w + 1:i + 1])
    return out


def features(ts, hi, lo, cl, implied_by_date):
    dates = [datetime.fromtimestamp(t / 1000, tz=timezone.utc).date() for t in ts]
    iv = np.array([implied_by_date.get(d, np.nan) for d in dates], float)
    N = len(cl)
    r = np.full(N, np.nan); r[1:] = np.diff(np.log(cl))
    pk = np.log(hi / lo) ** 2 / (4 * math.log(2))
    RV7, RV30, RV90 = ann(roll_mean(r ** 2, 7)), ann(roll_mean(r ** 2, 30)), ann(roll_mean(r ** 2, 90))
    pkv7, pkv30 = roll_mean(pk, 7), roll_mean(pk, 30)
    HAR = np.full(N, np.nan); cum_r2 = cum_pk = 0.0; cnt = 0
    for i in range(N):
        if not np.isnan(r[i]): cum_r2 += r[i] ** 2; cum_pk += pk[i]; cnt += 1
        if cnt < 60 or np.isnan(pkv30[i]): continue
        HAR[i] = ann((0.6 * pkv7[i] + 0.4 * pkv30[i]) * cum_r2 / cum_pk)
    DD30 = np.full(N, np.nan); RU30 = np.full(N, np.nan)
    for i in range(29, N):
        DD30[i] = (cl[i] / np.max(hi[i - 29:i + 1]) - 1) * 100
        RU30[i] = (cl[i] / np.min(lo[i - 29:i + 1]) - 1) * 100
    DPCT = np.full(N, np.nan)
    for i in range(N):
        w = iv[max(0, i - 364):i + 1]; w = w[~np.isnan(w)]
        if len(w) >= 60 and not np.isnan(iv[i]): DPCT[i] = (np.sum(w <= iv[i]) / len(w)) * 100
    VRP = iv - HAR; RATIO = RV7 / RV30
    def regime(i):
        if any(np.isnan(x[i]) for x in (VRP, RATIO, DD30, DPCT)): return None
        if VRP[i] < 0 or RATIO[i] > 1.3: return "Stressed"
        if DD30[i] < -20: return "Trending down"
        if RU30[i] > 20: return "Trending up"
        if RATIO[i] < 0.85 and DPCT[i] > 60: return "Post-shock decay"
        return "Calm"
    REG = [regime(i) for i in range(N)]
    FWD14 = np.full(N, np.nan)
    for i in range(N - H): FWD14[i] = ann(np.mean(r[i + 1:i + 1 + H] ** 2))
    return dict(dates=dates, iv=iv, r=r, hi=hi, lo=lo, cl=cl, RV7=RV7, RV30=RV30, RV90=RV90, PK7=ann(pkv7), PK30=ann(pkv30),
                HAR=HAR, VRP=VRP, RATIO=RATIO, DD30=DD30, RU30=RU30, DPCT=DPCT, REG=REG, FWD14=FWD14, HARV=iv - FWD14, N=N)


def ot(S, B, s, T, up):
    v = s * math.sqrt(T); d1 = (math.log(S / B) + 0.5 * v * v) / v; d2 = d1 - v
    return norm.cdf(d2) + (S / B) * norm.cdf(d1) if up else norm.cdf(-d2) + (S / B) * norm.cdf(-d1)


def bs(S, K, s, T, cp):
    v = s * math.sqrt(T); d1 = (math.log(S / K) + 0.5 * v * v) / v; d2 = d1 - v
    return S * norm.cdf(d1) - K * norm.cdf(d2) if cp == "C" else K * norm.cdf(-d2) - S * norm.cdf(-d1)


def trades(f, keep=lambda i: True):
    out, naked = [], []
    z = norm.ppf(0.75); T = H / 365
    for i in range(f["N"] - H):
        if f["REG"][i] is None or np.isnan(f["iv"][i]) or not keep(i): continue
        s = f["iv"][i] / 100; S = f["cl"][i]
        for name, m, up in TOUCHES:
            B = S * m; prem = ot(S, B, s, T, up)
            hit = (np.max(f["hi"][i + 1:i + 1 + H]) >= B) if up else (np.min(f["lo"][i + 1:i + 1 + H]) <= B)
            out.append(dict(i=i, regime=f["REG"][i], touch=name, premium=prem, hit=bool(hit), pnl=prem - float(hit)))
        v = s * math.sqrt(T); ST = f["cl"][i + H]
        Kp = S * math.exp(-z * v + 0.5 * v * v); Kc = S * math.exp(z * v + 0.5 * v * v)
        naked.append(dict(i=i, regime=f["REG"][i], leg="25-delta put", pnl=(bs(S, Kp, s, T, "P") - max(Kp - ST, 0)) / S * 100))
        naked.append(dict(i=i, regime=f["REG"][i], leg="25-delta call", pnl=(bs(S, Kc, s, T, "C") - max(ST - Kc, 0)) / S * 100))
    return out, naked


def summarise(f, tr, idx):
    rows = []
    for g in ORDER:
        ix = [i for i in idx if f["REG"][i] == g]
        hv = np.array([f["HARV"][i] for i in ix if not np.isnan(f["HARV"][i])])
        tp = [t for t in tr if t["regime"] == g]
        rows.append(dict(regime=g, days=len(ix), share_pct=r2(len(ix) / max(1, sum(1 for i in idx if f["REG"][i])) * 100, 1),
                         harvest_mean=r2(hv.mean()) if len(hv) else None, harvest_median=r2(np.median(hv)) if len(hv) else None,
                         harvest_pos_pct=r2((hv > 0).mean() * 100, 1) if len(hv) else None,
                         harvest_worst=r2(hv.min()) if len(hv) else None,
                         touch_pnl_c=r2(np.mean([t["pnl"] for t in tp]) * 100) if tp else None,
                         touch_hit_pct=r2(np.mean([t["hit"] for t in tp]) * 100, 1) if tp else None,
                         touch_worst_day_c=r2(min(sum(t["pnl"] for t in tp if t["i"] == i) for i in set(t["i"] for t in tp)) * 100) if tp else None))
    return rows


def run(asset, f, implied_name, input_note, src_text, out_dir):
    N, dates = f["N"], f["dates"]
    tr, nk = trades(f)
    daily = [dict(date=dates[i].isoformat(), close=r2(f["cl"][i], 3 if f["cl"][i] < 1000 else 1), high=r2(f["hi"][i], 3 if f["cl"][i] < 1000 else 1),
                  low=r2(f["lo"][i], 3 if f["cl"][i] < 1000 else 1), dvol=r2(f["iv"][i]), rv7=r2(f["RV7"][i]), rv30=r2(f["RV30"][i]),
                  pk7=r2(f["PK7"][i]), pk30=r2(f["PK30"][i]), har=r2(f["HAR"][i]), vrp=r2(f["VRP"][i]), ratio=r2(f["RATIO"][i], 3),
                  dd30=r2(f["DD30"][i]), ru30=r2(f["RU30"][i]), dvol_pct=r2(f["DPCT"][i], 1), regime=f["REG"][i],
                  fwd14=r2(f["FWD14"][i]), harvest14=r2(f["HARV"][i])) for i in range(N)]
    summary = summarise(f, tr, range(N))
    touch_heat = []
    for g in ORDER:
        for name, _, _ in TOUCHES:
            tp = [t for t in tr if t["regime"] == g and t["touch"] == name]
            touch_heat.append(dict(regime=g, touch=name, n=len(tp),
                                   pnl_c=r2(np.mean([t["pnl"] for t in tp]) * 100) if tp else None,
                                   hit_pct=r2(np.mean([t["hit"] for t in tp]) * 100, 1) if tp else None,
                                   premium_c=r2(np.mean([t["premium"] for t in tp]) * 100) if tp else None))
    VB = [(-99, -10, "< -10"), (-10, -5, "-10 to -5"), (-5, 0, "-5 to 0"), (0, 5, "0 to 5"), (5, 10, "5 to 10"), (10, 99, "> 10")]
    RB = [(0, 0.7, "< 0.7"), (0.7, 0.9, "0.7–0.9"), (0.9, 1.1, "0.9–1.1"), (1.1, 1.3, "1.1–1.3"), (1.3, 99, "> 1.3")]
    heat = []
    for a, b, vl in VB:
        for c, d, rl in RB:
            ix = [i for i in range(N) if not np.isnan(f["VRP"][i]) and not np.isnan(f["RATIO"][i]) and not np.isnan(f["HARV"][i])
                  and a <= f["VRP"][i] < b and c <= f["RATIO"][i] < d]
            hv = np.array([f["HARV"][i] for i in ix])
            heat.append(dict(vrp_bin=vl, ratio_bin=rl, n=len(ix), harvest_mean=r2(hv.mean()) if len(ix) else None,
                             pos_pct=r2((hv > 0).mean() * 100, 1) if len(ix) else None))
    month = []
    for y in sorted(set(d.year for d in dates)):
        for mth in range(1, 13):
            ix = [i for i in range(N) if dates[i].year == y and dates[i].month == mth]
            if not ix: continue
            rr = np.array([f["r"][i] for i in ix if not np.isnan(f["r"][i])])
            hv = np.array([f["HARV"][i] for i in ix if not np.isnan(f["HARV"][i])])
            month.append(dict(month=f"{y}-{mth:02d}", year=y, mon=mth, rv=r2(ann(np.mean(rr ** 2))) if len(rr) else None,
                              dvol=r2(np.nanmean([f["iv"][i] for i in ix])), harvest_mean=r2(hv.mean()) if len(hv) else None))
    naked = []
    for g in ORDER + ["All"]:
        for leg in ("25-delta put", "25-delta call"):
            a = np.array([x["pnl"] for x in nk if x["leg"] == leg and (g == "All" or x["regime"] == g)])
            naked.append(dict(id=f"{g}|{leg}", regime=g, leg=leg, n=len(a), mean_pct=r2(a.mean()) if len(a) else None,
                              win_pct=r2((a > 0).mean() * 100, 1) if len(a) else None, worst_pct=r2(a.min()) if len(a) else None,
                              mean_over_sd=r2(a.mean() / a.std()) if len(a) > 1 and a.std() > 0 else None))
    last = N - 1
    current = [dict(date=dates[last].isoformat(), regime=f["REG"][last], close=daily[last]["close"], dvol=r2(f["iv"][last]),
                    rv7=r2(f["RV7"][last]), rv30=r2(f["RV30"][last]), pk7=r2(f["PK7"][last]), har=r2(f["HAR"][last]),
                    vrp=r2(f["VRP"][last]), ratio=r2(f["RATIO"][last], 3), dd30=r2(f["DD30"][last]), dvol_pct=r2(f["DPCT"][last], 1),
                    implied_name=implied_name, asset=asset)]
    meta = [dict(label="regime_core.py", value=src_text, type="code", lang="python"), dict(label="Input", value=input_note)]
    os.makedirs(out_dir, exist_ok=True)
    for name, rows in (("daily", daily), ("summary", summary), ("touch_heat", touch_heat), ("vrp_heat", heat), ("month", month),
                       ("current", current), ("naked", naked)):
        json.dump(dict(rows=rows, meta=meta), open(os.path.join(out_dir, f"{name}.json"), "w"), indent=0)
    return dict(daily=daily, summary=summary, touch_heat=touch_heat, heat=heat, month=month, current=current, naked=naked, trades=tr)

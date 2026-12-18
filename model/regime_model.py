"""
regime_model.py - BTC vol regimes for a short-vol / short-touch book, from Deribit daily data.

Inputs: BTC-PERPETUAL daily bars (08:00 UTC) and DVOL (Deribit 30-day implied vol index), Jan 2025 - Dec 2026.
Per day t (no look-ahead in anything used to classify):
  RV7, RV30      close-to-close realised vol, annualised (365 days)
  PK7, PK30      Parkinson (high-low) realised vol
  HAR            realised-vol forecast: 0.6 x 7-day + 0.4 x 30-day Parkinson variance, rescaled to
                 close-to-close terms (column kept as 'har' for continuity)
  VRP            DVOL - HAR forecast (vol points): the premium on offer
  RATIO          RV7 / RV30: is realised heating up or calming down
  DD30, RU30     drawdown from 30-day high / rally from 30-day low
  DVOL_PCT       DVOL percentile over the trailing year
Regimes (first that applies):
  Stressed          VRP < 0, or RATIO > 1.3
  Trending down     DD30 < -20%
  Trending up       RU30 > +20%
  Post-shock decay  RATIO < 0.85 and DVOL_PCT > 60%
  Calm              everything else
Outcomes (look-ahead, used only to judge the regimes):
  HARVEST14   DVOL_t - realised vol over t+1..t+14 (vol points; > 0 means selling vol paid)
  Short touches sold at t: one-touch up/down at +/-10% and +/-15%, 14 days, priced at DVOL with the
  zero-drift reflection formula; P&L per $1 = premium - 1{daily high/low reached the level within 14 days}.
"""
import json, math, os
from datetime import datetime, timezone
import numpy as np
from scipy.stats import norm
from deribit_daily_raw import PERP, DVOL

D = 86400000
# ---------------- assemble
ts, hi, lo, cl = [], [], [], []
for i, s in enumerate(PERP):
    k0 = 0 if i == 0 else 1
    n = len(s["close"])
    for j in range(k0, n):
        ts.append(s["first"] + j * D); hi.append(s["high"][j]); lo.append(s["low"][j]); cl.append(s["close"][j])
ts, hi, lo, cl = map(np.array, (ts, hi, lo, cl))
ts, hi, lo, cl = ts[:-1], hi[:-1], lo[:-1], cl[:-1]          # drop today's partial bar
dates = [datetime.fromtimestamp(t / 1000, tz=timezone.utc).date() for t in ts]
dv = {}
for t0, vals in DVOL:
    for j, v in enumerate(vals):
        dv[datetime.fromtimestamp((t0 + j * D) / 1000, tz=timezone.utc).date()] = v
dvol = np.array([dv.get(d, np.nan) for d in dates])

N = len(cl)
r = np.full(N, np.nan); r[1:] = np.diff(np.log(cl))
pk = np.log(hi / lo) ** 2 / (4 * math.log(2))
def roll_mean(x, w):
    out = np.full(N, np.nan)
    for i in range(N):
        if i - w + 1 >= 0 and not np.any(np.isnan(x[i - w + 1:i + 1])): out[i] = np.mean(x[i - w + 1:i + 1])
    return out
ann = lambda v: np.sqrt(v * 365) * 100
RV7, RV30 = ann(roll_mean(r ** 2, 7)), ann(roll_mean(r ** 2, 30))
PK7, PK30 = ann(roll_mean(pk, 7)), ann(roll_mean(pk, 30))
RATIO = RV7 / RV30

# Realised-vol forecast: a fixed blend of 7- and 30-day Parkinson vol, rescaled to close-to-close terms with the
# ratio of close-to-close to Parkinson variance seen so far (expanding, no look-ahead). A log-HAR regression was
# tried first; on two years of daily bars it forecast the next 14 days worse than this blend, so it was dropped.
H = 14
pkv7, pkv30 = roll_mean(pk, 7), roll_mean(pk, 30)
HAR = np.full(N, np.nan)
cum_r2, cum_pk, cnt = 0.0, 0.0, 0
for i in range(N):
    if not np.isnan(r[i]): cum_r2 += r[i] ** 2; cum_pk += pk[i]; cnt += 1
    if cnt < 60 or np.isnan(pkv30[i]): continue
    scale = cum_r2 / cum_pk
    HAR[i] = ann((0.6 * pkv7[i] + 0.4 * pkv30[i]) * scale)
VRP = dvol - HAR

DD30 = np.full(N, np.nan); RU30 = np.full(N, np.nan)
for i in range(29, N):
    DD30[i] = (cl[i] / np.max(hi[i - 29:i + 1]) - 1) * 100
    RU30[i] = (cl[i] / np.min(lo[i - 29:i + 1]) - 1) * 100
DPCT = np.full(N, np.nan)
for i in range(N):
    w = dvol[max(0, i - 364):i + 1]; w = w[~np.isnan(w)]
    if len(w) >= 60: DPCT[i] = (np.sum(w <= dvol[i]) / len(w)) * 100

def regime(i):
    if any(np.isnan(x[i]) for x in (VRP, RATIO, DD30, DPCT)): return None
    if VRP[i] < 0 or RATIO[i] > 1.3: return "Stressed"
    if DD30[i] < -20: return "Trending down"
    if RU30[i] > 20: return "Trending up"
    if RATIO[i] < 0.85 and DPCT[i] > 60: return "Post-shock decay"
    return "Calm"
REG = [regime(i) for i in range(N)]

# ---------------- outcomes
FWD14 = np.full(N, np.nan)
for i in range(N - H): FWD14[i] = ann(np.mean(r[i + 1:i + 1 + H] ** 2))
HARV = dvol - FWD14

def ot(S, B, s, T, up):
    v = s * math.sqrt(T); d1 = (math.log(S / B) + 0.5 * v * v) / v; d2 = d1 - v
    return norm.cdf(d2) + (S / B) * norm.cdf(d1) if up else norm.cdf(-d2) + (S / B) * norm.cdf(-d1)
TOUCHES = [("Reach +10%", 1.10, True), ("Reach +15%", 1.15, True), ("Dip -10%", 0.90, False), ("Dip -15%", 0.85, False)]
trades = []
for i in range(N - H):
    if REG[i] is None or np.isnan(dvol[i]): continue
    s = dvol[i] / 100
    for name, m, up in TOUCHES:
        B = cl[i] * m; prem = ot(cl[i], B, s, H / 365, up)
        hit = (np.max(hi[i + 1:i + 1 + H]) >= B) if up else (np.min(lo[i + 1:i + 1 + H]) <= B)
        trades.append(dict(i=i, regime=REG[i], touch=name, premium=prem, hit=bool(hit), pnl=prem - float(hit)))

ORDER = ["Calm", "Post-shock decay", "Trending up", "Trending down", "Stressed"]
r2 = lambda x, n=2: None if x is None or (isinstance(x, float) and math.isnan(x)) else round(float(x), n)

daily = []
for i in range(N):
    daily.append(dict(date=dates[i].isoformat(), close=r2(cl[i], 1), high=r2(hi[i], 1), low=r2(lo[i], 1), dvol=r2(dvol[i]),
                      rv7=r2(RV7[i]), rv30=r2(RV30[i]), pk7=r2(PK7[i]), pk30=r2(PK30[i]), har=r2(HAR[i]), vrp=r2(VRP[i]),
                      ratio=r2(RATIO[i], 3), dd30=r2(DD30[i]), ru30=r2(RU30[i]), dvol_pct=r2(DPCT[i], 1),
                      regime=REG[i], fwd14=r2(FWD14[i]), harvest14=r2(HARV[i])))

summary = []
for g in ORDER:
    ix = [i for i in range(N) if REG[i] == g]
    hv = np.array([HARV[i] for i in ix if not np.isnan(HARV[i])])
    tp = [t for t in trades if t["regime"] == g]
    row = dict(regime=g, days=len(ix), share_pct=r2(len(ix) / max(1, sum(1 for x in REG if x)) * 100, 1),
               harvest_mean=r2(hv.mean()) if len(hv) else None, harvest_median=r2(np.median(hv)) if len(hv) else None,
               harvest_pos_pct=r2((hv > 0).mean() * 100, 1) if len(hv) else None, harvest_worst=r2(hv.min()) if len(hv) else None,
               touch_pnl_c=r2(np.mean([t["pnl"] for t in tp]) * 100) if tp else None,
               touch_hit_pct=r2(np.mean([t["hit"] for t in tp]) * 100, 1) if tp else None,
               touch_worst_day_c=r2(min(sum(t["pnl"] for t in tp if t["i"] == i) for i in set(t["i"] for t in tp)) * 100) if tp else None)
    summary.append(row)

touch_heat = []
for g in ORDER:
    for name, _, _ in TOUCHES:
        tp = [t for t in trades if t["regime"] == g and t["touch"] == name]
        touch_heat.append(dict(regime=g, touch=name, n=len(tp),
                               pnl_c=r2(np.mean([t["pnl"] for t in tp]) * 100) if tp else None,
                               hit_pct=r2(np.mean([t["hit"] for t in tp]) * 100, 1) if tp else None,
                               premium_c=r2(np.mean([t["premium"] for t in tp]) * 100) if tp else None))

VB = [(-99, -10, "< -10"), (-10, -5, "-10 to -5"), (-5, 0, "-5 to 0"), (0, 5, "0 to 5"), (5, 10, "5 to 10"), (10, 99, "> 10")]
RB = [(0, 0.7, "< 0.7"), (0.7, 0.9, "0.7–0.9"), (0.9, 1.1, "0.9–1.1"), (1.1, 1.3, "1.1–1.3"), (1.3, 99, "> 1.3")]
heat = []
for a, b, vl in VB:
    for c, d, rl in RB:
        ix = [i for i in range(N) if not np.isnan(VRP[i]) and not np.isnan(RATIO[i]) and not np.isnan(HARV[i])
              and a <= VRP[i] < b and c <= RATIO[i] < d]
        hv = np.array([HARV[i] for i in ix])
        heat.append(dict(vrp_bin=vl, ratio_bin=rl, n=len(ix), harvest_mean=r2(hv.mean()) if len(ix) else None,
                         pos_pct=r2((hv > 0).mean() * 100, 1) if len(ix) else None))

month = []
for y in sorted(set(d.year for d in dates)):
    for mth in range(1, 13):
        ix = [i for i in range(N) if dates[i].year == y and dates[i].month == mth]
        if not ix: continue
        rr = np.array([r[i] for i in ix if not np.isnan(r[i])])
        hv = np.array([HARV[i] for i in ix if not np.isnan(HARV[i])])
        dvm = np.nanmean([dvol[i] for i in ix])
        month.append(dict(month=f"{y}-{mth:02d}", year=y, mon=mth, rv=r2(ann(np.mean(rr ** 2))) if len(rr) else None,
                          dvol=r2(dvm), harvest_mean=r2(hv.mean()) if len(hv) else None))

last = N - 1
current = [dict(date=dates[last].isoformat(), regime=REG[last], close=r2(cl[last], 1), dvol=r2(dvol[last]), rv7=r2(RV7[last]),
                rv30=r2(RV30[last]), pk7=r2(PK7[last]), har=r2(HAR[last]), vrp=r2(VRP[last]), ratio=r2(RATIO[last], 3),
                dd30=r2(DD30[last]), dvol_pct=r2(DPCT[last], 1))]

src = open(os.path.abspath(__file__)).read()
meta = [dict(label="regime_model.py", value=src, type="code", lang="python"),
        dict(label="Input", value="Deribit BTC-PERPETUAL daily bars and BTC DVOL daily, 31 Dec 2024 to 17 Dec 2026 (public API, pulled 18 Dec 2026)")]
os.makedirs("out", exist_ok=True)
for name, rows in (("daily", daily), ("summary", summary), ("touch_heat", touch_heat), ("vrp_heat", heat), ("month", month), ("current", current)):
    json.dump(dict(rows=rows, meta=meta), open(f"out/{name}.json", "w"), indent=0)
print(json.dumps(current, indent=1))
for s_ in summary: print(s_)
for t_ in touch_heat: print(t_)

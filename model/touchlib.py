"""
touchlib.py - shared pieces for the v2 backtests: Polymarket-style windows and levels, Binance settlement,
local-vol / flat-vol touch prices, regime inputs from Deribit data.
"""
import math, os, sys
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo
import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE); sys.path.insert(0, ROOT)
from lv_touch import touch_pde, value_at, ot_flat, YEAR      # noqa: E402

ET = ZoneInfo("America/New_York"); UTC = timezone.utc
DAY_MS = 86400000
FEE_RATE = 0.01                                 # Polymarket taker fee: FEE_RATE x p x (1 - p) per share
PDE_NX, PDE_SPD, PDE_MAX_STEPS = 250, 24, 1000  # max error vs reflection formula < 0.01c (tests/test_pricing.py)


# ---------------------------------------------------------------- windows
def month_end_et(d):
    """23:59:59 ET on the last day of d's month, as an aware UTC datetime."""
    nxt = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
    last = nxt - timedelta(days=1)
    return datetime(last.year, last.month, last.day, 23, 59, 59, tzinfo=ET).astimezone(UTC)


def year_end_et(y):
    return datetime(y, 12, 31, 23, 59, 59, tzinfo=ET).astimezone(UTC)


def month_start_et(d):
    return datetime(d.year, d.month, 1, 0, 0, 0, tzinfo=ET).astimezone(UTC)


def t0_utc(d, hour=8):
    return datetime(d.year, d.month, d.day, hour, tzinfo=UTC)


def to_ms(dt):
    return int(dt.timestamp() * 1000)


def fee(p):
    return FEE_RATE * p * (1 - p)


# ---------------------------------------------------------------- levels
PCT_LEVELS = [("Reach +10%", 1.10, True), ("Reach +15%", 1.15, True), ("Dip -10%", 0.90, False), ("Dip -15%", 0.85, False)]


def round_step(coin, S):
    """Polymarket-style ladder spacing. BTC $5k ($2.5k below $60k, as Polymarket's Dec 2026 ladder used),
    ETH $100 / $200 / $500, SOL $10 ($5 below $50)."""
    if coin == "BTC": return 5000.0 if S >= 60000 else 2500.0
    if coin == "ETH": return 100.0 if S < 2500 else 200.0 if S < 5000 else 500.0
    if coin == "SOL": return 10.0 if S >= 50 else 5.0
    raise ValueError(coin)


def round_levels(coin, S, lo=0.01, hi=0.30):
    """Round levels with 1% < |B/S - 1| <= 30%: (label, B, up)."""
    st = round_step(coin, S); out = []
    k0 = math.floor(S * (1 - hi) / st); k1 = math.ceil(S * (1 + hi) / st)
    for kk in range(max(1, k0), k1 + 1):
        B = kk * st; dist = B / S - 1
        if lo < abs(dist) <= hi: out.append((f"{'Reach' if dist > 0 else 'Dip'} {B:g}", B, dist > 0))
    return out


def dist_bucket(dist_pct):
    a = abs(dist_pct)
    for lo, hi, lab in ((0, 5, "0-5%"), (5, 10, "5-10%"), (10, 15, "10-15%"), (15, 20, "15-20%"), (20, 30, "20-30%"), (30, 1e9, ">30%")):
        if lo <= a < hi: return lab
    return ">30%"


def dte_bucket(days):
    for lo, hi, lab in ((0, 3, "0-3d"), (3, 7, "3-7d"), (7, 14, "7-14d"), (14, 21, "14-21d"), (21, 32, "21-31d"), (32, 1e9, ">31d")):
        if lo <= days < hi: return lab
    return ">31d"


DIST_ORDER = ["0-5%", "5-10%", "10-15%", "15-20%", "20-30%", ">30%"]
DTE_ORDER = ["0-3d", "3-7d", "7-14d", "14-21d", "21-31d", ">31d"]


# ---------------------------------------------------------------- Binance settlement
class Minutes:
    """Binance 1-minute klines as arrays: price at a time, extremes over a window."""

    def __init__(self, df):
        self.ts = df["ts"].to_numpy(np.int64); self.o = df["open"].to_numpy(float)
        self.h = df["high"].to_numpy(float); self.l = df["low"].to_numpy(float); self.c = df["close"].to_numpy(float)

    def price_at(self, t_ms, max_gap_min=5):
        """Open of the candle starting at t (or the last close before it, if within max_gap)."""
        i = int(np.searchsorted(self.ts, t_ms))
        if i < len(self.ts) and self.ts[i] == t_ms: return float(self.o[i])
        if i > 0 and t_ms - self.ts[i - 1] <= max_gap_min * 60000: return float(self.c[i - 1])
        return None

    def extremes(self, t0_ms, t1_ms):
        """(max high, min low, coverage) over candles opening in [t0, t1]."""
        i0 = int(np.searchsorted(self.ts, t0_ms)); i1 = int(np.searchsorted(self.ts, t1_ms, side="right"))
        if i1 <= i0: return None, None, 0.0
        n_exp = (t1_ms - t0_ms) // 60000 + 1
        return float(self.h[i0:i1].max()), float(self.l[i0:i1].min()), (i1 - i0) / n_exp

    def last_ts(self):
        return int(self.ts[-1])

    def first_touch(self, t0_ms, t1_ms, B, up):
        i0 = int(np.searchsorted(self.ts, t0_ms)); i1 = int(np.searchsorted(self.ts, t1_ms, side="right"))
        seg = self.h[i0:i1] >= B if up else self.l[i0:i1] <= B
        j = int(np.argmax(seg)) if seg.any() else -1
        return None if j < 0 else int(self.ts[i0 + j])


# ---------------------------------------------------------------- pricing
def pde_steps(T):
    days = T * 365
    return PDE_SPD if days * PDE_SPD <= PDE_MAX_STEPS else max(2, int(PDE_MAX_STEPS / days))


def touch_lv(p_T, T, S0, B, up):
    """lv_touch Crank-Nicolson one-touch on the SVI slice p_T for maturity T (smile shape fixed in time to T),
    barrier relative to spot (zero drift, spot = forward)."""
    b = math.log(B / S0)
    if (up and b <= 0) or ((not up) and b >= 0): return 1.0
    if abs(b) > 1.2: return 0.0
    x, V, _ = touch_pde(b, up, p_T, T, T, nx=PDE_NX, steps_per_day=pde_steps(T))
    return min(max(value_at(x, V, 0.0), 0.0), 1.0)


def touch_flat(S0, B, sig, T, up):
    if sig is None or not np.isfinite(sig) or sig <= 0: return None
    if (up and B <= S0) or ((not up) and B >= S0): return 1.0
    return float(min(max(ot_flat(S0, B, sig, T, up), 0.0), 1.0))


# ---------------------------------------------------------------- regime inputs
def bars_from_minutes(m, start, end):
    """Daily bars opening 08:00 UTC from Binance minutes (fallback where Deribit perp bars are missing)."""
    rows = []
    d = start
    while d <= end:
        t0 = to_ms(t0_utc(d)); t1 = t0 + DAY_MS - 60000
        i0 = int(np.searchsorted(m.ts, t0)); i1 = int(np.searchsorted(m.ts, t1, side="right"))
        if i1 - i0 > 1300:
            rows.append(dict(ts=t0, open=m.o[i0], high=m.h[i0:i1].max(), low=m.l[i0:i1].min(), close=m.c[i1 - 1]))
        d += timedelta(days=1)
    return pd.DataFrame(rows)


def build_bars(perp, minutes, start, end):
    """Deribit perp daily bars (08:00 UTC), gaps filled from Binance-derived bars. Returns (DataFrame, n_filled)."""
    p = perp.copy()
    p = p[(p.ts >= to_ms(t0_utc(start))) & (p.ts <= to_ms(t0_utc(end)))]
    want = [to_ms(t0_utc(start + timedelta(days=i))) for i in range((end - start).days + 1)]
    have = set(p.ts.astype(np.int64))
    miss = [t for t in want if t not in have]
    filled = 0
    if miss and minutes is not None:
        fb = bars_from_minutes(minutes, start, end)
        fb = fb[fb.ts.isin(miss)]
        filled = len(fb)
        p = pd.concat([p, fb])
    p = p.drop_duplicates("ts").sort_values("ts").reset_index(drop=True)
    # keep the longest contiguous run ending at the last bar
    ts = p.ts.to_numpy(np.int64); gaps = np.where(np.diff(ts) != DAY_MS)[0]
    if len(gaps): p = p.iloc[gaps[-1] + 1:].reset_index(drop=True)
    return p, filled

"""Deribit public REST (read-only): instruments, option trade history, perpetual daily bars, DVOL.

BTC and ETH options are inverse (premium in coin); SOL options are SOL_USDC linear (premium in USDC) and are listed
under currency USDC. Trade history by time range comes from history.deribit.com (from 2024-11-21; www.deribit.com
returns an empty list for this endpoint).
"""
import re, time
from datetime import datetime, timezone, timedelta
import numpy as np
import pandas as pd
import requests
from .http import Client, Blocked, cache_path, load_cached, save_cached

COINS = {
    "BTC": dict(currency="BTC", prefix="BTC-", unit="coin", perp="BTC-PERPETUAL", dvol="BTC"),
    "ETH": dict(currency="ETH", prefix="ETH-", unit="coin", perp="ETH-PERPETUAL", dvol="ETH"),
    "SOL": dict(currency="USDC", prefix="SOL_USDC-", unit="usd", perp="SOL_USDC-PERPETUAL", dvol=None),
}
WWW, HIST = "https://www.deribit.com/api/v2/public/", "https://history.deribit.com/api/v2/public/"
MONTHS = dict(JAN=1, FEB=2, MAR=3, APR=4, MAY=5, JUN=6, JUL=7, AUG=8, SEP=9, OCT=10, NOV=11, DEC=12)
DAY_MS = 86400000
KEEP = ("trade_id", "instrument_name", "timestamp", "price", "amount", "iv", "index_price", "mark_price",
        "direction", "underlying_price")

_client = Client("deribit", min_interval=0.08)
_trade_host = {}            # coin -> host that serves old trades


def now_ms():
    return int(time.time() * 1000)


def ms(dt):
    return int(dt.replace(tzinfo=timezone.utc).timestamp() * 1000) if dt.tzinfo is None else int(dt.timestamp() * 1000)


def parse_instrument(name):
    """'BTC-27DEC24-100000-C' / 'SOL_USDC-28MAR25-147d5-P' -> (expiry datetime 08:00 UTC, strike, 'C'/'P'); None if not an option."""
    m = re.match(r"^[A-Z_]+-(\d{1,2})([A-Z]{3})(\d{2})-([\dd.]+)-([CP])$", name)
    if not m: return None
    d, mon, yy, k, cp = m.groups()
    exp = datetime(2000 + int(yy), MONTHS[mon], int(d), 8, 0, tzinfo=timezone.utc)
    return exp, float(k.replace("d", ".")), cp


def _api(method, params, host=WWW):
    res = _client.get(host + method, params=params)
    if "error" in res: raise RuntimeError(f"Deribit {method} {params}: {res['error']}")
    return res["result"]


def instruments(coin, expired):
    """Option instruments (live, or expired=True). Cached per pull date."""
    A = COINS[coin]
    p = cache_path("deribit", "instruments", f"{coin}_{'expired' if expired else 'live'}_{datetime.now(timezone.utc):%Y%m%d}.json")
    got = load_cached(p)
    if got is not None: return got
    out = []
    for host in (WWW, HIST):
        try:
            res = _api("get_instruments", dict(currency=A["currency"], kind="option", expired=str(expired).lower()), host)
        except (requests.HTTPError, RuntimeError):
            continue
        out = [r for r in res if r["instrument_name"].startswith(A["prefix"])]
        if out: break
    save_cached(p, out)
    return out


def _page_trades(coin, start, end, host):
    A = COINS[coin]; out = {}; s = start
    while True:
        res = _api("get_last_trades_by_currency_and_time",
                   dict(currency=A["currency"], kind="option", start_timestamp=s, end_timestamp=end, count=1000,
                        sorting="asc", include_old="true"), host)
        tr = res.get("trades", [])
        for t in tr:
            if t["instrument_name"].startswith(A["prefix"]):
                out[t["trade_id"]] = {k: t[k] for k in KEEP if k in t} | dict(block=bool(t.get("block_trade_id")),
                                                                              combo=bool(t.get("combo_id")))
        if not res.get("has_more") or not tr: break
        last = tr[-1]["timestamp"]
        s = last + 1 if last <= s else last          # all 1000 on one ms (rare): step past it
    return sorted(out.values(), key=lambda t: (t["timestamp"], str(t["trade_id"])))


def _probe_host(coin):
    """Which host returns old trades? Probe a busy window ~400 days back."""
    if coin in _trade_host: return _trade_host[coin]
    t0 = (now_ms() // DAY_MS - 400) * DAY_MS + 6 * 3600000
    for host in (WWW, HIST):
        try:
            if _page_trades(coin, t0, t0 + 3600000, host):
                _trade_host[coin] = host; return host
        except (requests.HTTPError, RuntimeError):
            continue
    _trade_host[coin] = HIST
    return HIST


def trades(coin, start_ms, end_ms):
    """All option trades for a coin in [start_ms, end_ms). history.deribit.com serves this endpoint for old and recent
    windows alike (www.deribit.com answers it with an empty list, checked Dec 2026); www is only a fallback on errors.
    Cached (gzip JSON) once the window is > 1 hour old; an empty answer for a window < 30 days old is not cached."""
    p = cache_path("deribit", "trades", coin, f"{start_ms}_{end_ms}.json.gz")
    got = load_cached(p)
    if got is not None and (got or end_ms < now_ms() - 30 * DAY_MS): return got
    try:
        out = _page_trades(coin, start_ms, end_ms, HIST)
    except (requests.HTTPError, RuntimeError):
        out = _page_trades(coin, start_ms, end_ms, WWW)
    if end_ms < now_ms() - 3600000 and (out or end_ms < now_ms() - 30 * DAY_MS): save_cached(p, out)
    return out


def perp_daily(coin, start, end):
    """Perpetual daily bars (Deribit 1D candles open 08:00 UTC). start/end: datetimes. Returns DataFrame."""
    inst = COINS[coin]["perp"]; frames = []
    t = ms(start); stop = ms(end)
    while t < stop:
        e = min(stop, t + 900 * DAY_MS)
        p = cache_path("deribit", "perp", f"{inst}_{t}_{e}.json")
        res = load_cached(p)
        if res is None:
            res = _api("get_tradingview_chart_data", dict(instrument_name=inst, start_timestamp=t, end_timestamp=e, resolution="1D"))
            if e < now_ms() - DAY_MS: save_cached(p, res)
        if res.get("ticks"):
            frames.append(pd.DataFrame(dict(ts=res["ticks"], open=res["open"], high=res["high"], low=res["low"], close=res["close"])))
        t = e
    if not frames: return pd.DataFrame(columns=["ts", "open", "high", "low", "close"])
    df = pd.concat(frames).drop_duplicates("ts", keep="last").sort_values("ts").reset_index(drop=True)
    return df


def dvol_daily(coin, start, end):
    """DVOL 1D candles (00:00 UTC). Returns DataFrame ts, open, high, low, close."""
    cur = COINS[coin]["dvol"]; rows = []
    s, e = ms(start), ms(end)
    p = cache_path("deribit", "dvol", f"{cur}_{s}_{e}.json")
    got = load_cached(p)
    if got is None:
        hi = e
        while True:
            res = _api("get_volatility_index_data", dict(currency=cur, start_timestamp=s, end_timestamp=hi, resolution="1D"))
            rows += res.get("data", [])
            c = res.get("continuation")
            if not c or not res.get("data") or c <= s: break
            hi = c
        got = rows
        if e < now_ms() - DAY_MS: save_cached(p, got)
    df = pd.DataFrame(got, columns=["ts", "open", "high", "low", "close"])
    return df.drop_duplicates("ts").sort_values("ts").reset_index(drop=True)

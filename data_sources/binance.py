"""Binance spot klines (1-minute by default; 1-hour for long histories) from data.binance.vision (public bulk files;
read-only, no API key).

Polymarket's crypto "hit price" markets settle on Binance spot 1-minute candle highs/lows, so these are the settlement
series. Monthly zips for complete months, daily zips for the current month. SHA-256 checked against .CHECKSUM files.
Spot files switched open_time from milliseconds to microseconds on 2025-01-01; both are normalised to ms here.
"""
import hashlib, io, os, zipfile
from datetime import date, datetime, timedelta, timezone
import numpy as np
import pandas as pd
from .http import Client, cache_path

BASE = "https://data.binance.vision/data/spot"
SYMBOL = {"BTC": "BTCUSDT", "ETH": "ETHUSDT", "SOL": "SOLUSDT"}
COLS = ["open_time", "open", "high", "low", "close", "volume", "close_time", "quote_volume", "trades", "tb_base", "tb_quote", "ignore"]
_client = Client("binance", min_interval=0.05)


def parse_csv(raw_bytes):
    """CSV bytes (with or without header) -> DataFrame[ts (ms, int64), open, high, low, close]."""
    df = pd.read_csv(io.BytesIO(raw_bytes), header=None, names=COLS, usecols=range(6))
    if not str(df.iloc[0, 0]).strip().isdigit(): df = df.iloc[1:]           # header row present
    ts = df["open_time"].astype("int64").to_numpy()
    ts = np.where(ts > 10 ** 14, ts // 1000, ts)                              # microseconds -> milliseconds
    return pd.DataFrame(dict(ts=ts.astype("int64"), open=df["open"].astype(float).to_numpy(), high=df["high"].astype(float).to_numpy(),
                             low=df["low"].astype(float).to_numpy(), close=df["close"].astype(float).to_numpy()))


def _fetch_zip(url):
    raw = _client.get(url, as_json=False, ok404=True)
    if raw is None: return None
    chk = _client.get(url + ".CHECKSUM", as_json=False, ok404=True)
    if chk is not None:
        want = chk.decode().split()[0].strip().lower()
        got = hashlib.sha256(raw).hexdigest()
        if want != got: raise RuntimeError(f"checksum mismatch for {url}")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        return parse_csv(z.read(z.namelist()[0]))


def month(coin, y, m, interval="1m"):
    sym = SYMBOL[coin]
    p = cache_path("binance", sym, f"{sym}-{interval}-{y}-{m:02d}.parquet")
    if os.path.exists(p): return pd.read_parquet(p)
    df = _fetch_zip(f"{BASE}/monthly/klines/{sym}/{interval}/{sym}-{interval}-{y}-{m:02d}.zip")
    if df is None: return None
    df.to_parquet(p, index=False)
    return df


def day(coin, d, interval="1m"):
    sym = SYMBOL[coin]
    p = cache_path("binance", sym, "daily", f"{sym}-{interval}-{d.isoformat()}.parquet")
    if os.path.exists(p): return pd.read_parquet(p)
    df = _fetch_zip(f"{BASE}/daily/klines/{sym}/{interval}/{sym}-{interval}-{d.isoformat()}.zip")
    if df is None: return None
    if d < datetime.now(timezone.utc).date(): df.to_parquet(p, index=False)
    return df


def klines(coin, start, end, interval="1m"):
    """Klines ("1m" or "1h") for [start, end] (dates). Monthly files where published, daily files otherwise."""
    frames, missing = [], []
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month):
        df = month(coin, y, m, interval)
        if df is None:                                           # month not yet published: fall back to daily files
            d = max(start, date(y, m, 1))
            last = min(end, (date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1)))
            while d <= last:
                dd = day(coin, d, interval)
                (frames.append(dd) if dd is not None else missing.append(d.isoformat()))
                d += timedelta(days=1)
        else:
            frames.append(df)
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    out = pd.concat(frames).drop_duplicates("ts").sort_values("ts").reset_index(drop=True) if frames else None
    return out, missing

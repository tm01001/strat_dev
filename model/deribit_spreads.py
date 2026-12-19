"""
deribit_spreads.py - Deribit option half-spread in vol terms, for the ask-smile hurdle of the view-free backtest.

Deribit's free history has trades but no historical order books, so a past day's bid/ask smile is not reported.
The backtest therefore uses a constant relative half-spread per coin, h = (ask - bid) / 2 / vega / mark iv, measured
on the quoted book and applied to every historical smile: ask vol(k) = mid vol(k) x (1 + h). That is an ESTIMATE
(one live book plus the saved 18 Dec snapshots; spreads may have been wider or tighter in the past).

Measurements written to data/derived/deribit_spreads.json:
  quoted_live     - live book (www.deribit.com get_book_summary_by_currency): options with 2-45 day expiries (the
                    maturities that price monthly ladders), |delta| <= 0.8, premium >= 2.5e-4 of the forward; median h.
                    This is the h the backtest uses (h_used).
  quoted_snapshot - the same measure on the saved 18 Dec snapshot (one expiry, 1 Jan 2027), as a second day.
  trades_effective- effective half-spread of recent fills: direction x (trade price - Deribit mark price) / vega / iv,
                    daily median over the smile's trades (block and combo trades excluded), median of the last 10 days.
                    Fills print much closer to Deribit's mark than the quotes, so this shows how conservative h is.

Usage
  python3 model/deribit_spreads.py [BTC ETH SOL]          # measure and write data/derived/deribit_spreads.json
"""
import argparse, json, math, os, sys
from datetime import date, datetime, timezone
import numpy as np
from scipy.stats import norm

HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE); sys.path.insert(0, ROOT)
from lv_touch import YEAR                              # noqa: E402

OUT = os.path.join(ROOT, "data", "derived", "deribit_spreads.json")
MIN_T_DAYS, MAX_T_DAYS, MAX_ABS_DELTA, MIN_PREM = 2.0, 45.0, 0.8, 2.5e-4
SNAPSHOTS = {"BTC": ("snapshot_20261218_1403.json", "coin"), "ETH": ("snapshot_eth_20261218_1934.json", "coin"),
             "SOL": ("snapshot_sol_20261218_1934.json", "usd")}


def rel_half_spread(bid, ask, mark_iv_pct, F, K, T, call, unit):
    """(ask - bid) / 2 in vol, relative to mark iv, via Black vega per unit forward; None if filtered out.
    unit: 'coin' (inverse options quoted in coin = Black / F) or 'usd' (linear, quoted in USD)."""
    conv = 1.0 if unit == "coin" else F
    iv = mark_iv_pct / 100; v = iv * math.sqrt(T); d1 = (-math.log(K / F) + 0.5 * v * v) / v
    delta = norm.cdf(d1) if call else norm.cdf(d1) - 1
    if abs(delta) > MAX_ABS_DELTA or bid / conv < MIN_PREM: return None
    return (ask - bid) / 2 / conv / (norm.pdf(d1) * math.sqrt(T)) / iv


def quoted_live(coin):
    from data_sources.deribit import COINS, _api, parse_instrument
    A = COINS[coin]; now = datetime.now(timezone.utc).timestamp(); out = []
    for r in _api("get_book_summary_by_currency", dict(currency=A["currency"], kind="option")):
        pi = parse_instrument(r["instrument_name"])
        if pi is None or not r["instrument_name"].startswith(A["prefix"]): continue
        if not r.get("bid_price") or not r.get("ask_price") or not r.get("mark_iv"): continue
        exp, K, cp = pi; T = (exp.timestamp() - now) / YEAR
        if not MIN_T_DAYS <= T * 365 <= MAX_T_DAYS: continue
        h = rel_half_spread(r["bid_price"], r["ask_price"], r["mark_iv"], float(r["underlying_price"]), K, T, cp == "C", A["unit"])
        if h is not None: out.append(h)
    return out


def quoted_snapshot(coin):
    """Same measure on the saved 18 Dec snapshot (one Deribit expiry, 1 Jan 2027)."""
    f, unit = SNAPSHOTS[coin]; p = os.path.join(ROOT, "data", f)
    if not os.path.exists(p): return None, []
    s = json.load(open(p)); F = float(s["forward"])
    T = (datetime.fromisoformat(s["deribit_expiry_utc"].replace("Z", "+00:00"))
         - datetime.fromisoformat(s["asof_utc"].replace("Z", "+00:00"))).total_seconds() / YEAR
    hs = [rel_half_spread(bp, ap, mv, F, K, T, cp == "C", unit) for K, cp, mv, bp, ap in s["deribit_otm"] if bp and ap]
    return s["asof_utc"], [h for h in hs if h is not None]


def trade_spreads(trades, unit):
    """Per-trade effective half-spread relative to iv: direction x (price - mark) / vega / iv (2-120 day expiries)."""
    from data_sources.deribit import parse_instrument
    out = []
    for t in trades:
        if t.get("block") or t.get("combo") or t.get("iv") is None or t.get("mark_price") is None: continue
        if t.get("direction") not in ("buy", "sell"): continue
        pi = parse_instrument(t["instrument_name"])
        if pi is None: continue
        exp, K, cp = pi; T = (exp.timestamp() * 1000 - t["timestamp"]) / 1000 / YEAR
        if not 2 <= T * 365 <= 120: continue
        F = float(t["index_price"]); conv = 1.0 if unit == "coin" else F
        iv = float(t["iv"]) / 100
        if not 0.01 < iv < 4: continue
        v = iv * math.sqrt(T); d1 = (-math.log(K / F) + 0.5 * v * v) / v
        delta = norm.cdf(d1) if cp == "C" else norm.cdf(d1) - 1
        if abs(delta) > MAX_ABS_DELTA or float(t["price"]) / conv < MIN_PREM: continue
        sign = 1.0 if t["direction"] == "buy" else -1.0
        h = sign * (float(t["price"]) - float(t["mark_price"])) / conv / (norm.pdf(d1) * math.sqrt(T)) / iv
        if abs(h) < 1: out.append(h)
    return out


def measure(coins, trade_days=10):
    import smiles as sm
    from data_sources.deribit import COINS
    res = dict(asof_utc=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
               definition="relative half-spread h = (ask - bid) / 2 / vega / mark iv; ask smile = mid smile x (1 + h)",
               filters=f"expiries {MIN_T_DAYS:g}-{MAX_T_DAYS:g} days, |delta| <= {MAX_ABS_DELTA}, premium >= {MIN_PREM} x forward",
               coins={})
    for coin in coins:
        q = quoted_live(coin); snap_t, qs = quoted_snapshot(coin)
        wins = sm.load(coin).groupby("date").window.first().to_dict()
        last = sorted(wins)[-trade_days:]
        daily = []
        for d in last:
            x = trade_spreads(sm.day_trades(coin, date.fromisoformat(d), wins[d]), COINS[coin]["unit"])
            if len(x) >= 10: daily.append(float(np.median(x)))
        res["coins"][coin] = dict(quoted_live=float(np.median(q)), quoted_live_n=len(q),
                                  quoted_snapshot=float(np.median(qs)) if qs else None, quoted_snapshot_n=len(qs),
                                  snapshot_asof_utc=snap_t, trades_effective=float(np.median(daily)) if daily else None,
                                  trades_days=f"{last[0]} to {last[-1]}", h_used=float(np.median(q)))
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump(res, open(OUT, "w"), indent=1)
    return res


def load():
    """{coin: h} as used by the backtest."""
    return {c: v["h_used"] for c, v in json.load(open(OUT))["coins"].items()}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("coins", nargs="*", default=["BTC", "ETH", "SOL"])
    a = ap.parse_args()
    print(json.dumps(measure([c.upper() for c in a.coins]), indent=1))

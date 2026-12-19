"""
polymarket_bt.py - Step 4: backtest selling Polymarket touch markets at their historical prices, and compare those
prices with the Step 3 smile fair value.

Markets: every monthly and yearly "What price will Bitcoin/Ethereum/Solana hit" event found via Gamma (slugs + search).
Window: monthly = 00:00 ET on the 1st to 23:59:59 ET on the last day; yearly = 1 Jan to 31 Dec 23:59:59 ET; by-date
ladders ("by March 31") = event start to 23:59:59 ET on that date; a market listed after its event started (e.g.
"hit $X again") counts from its own startDate.
Daily panel at 12:00 UTC: YES price = data-api price-history point at 12:00 UTC (at most 1 h old), treated as the mid.
Hourly buckets exist only for recent monthly ladders; older and yearly / by-date ladders have 12 h buckets (00:00 and
12:00 UTC), so 12:00 is the latest daily time with a fresh price for every market. (An 08:00 panel would use the 8-hour-old
00:00 point, which biased near-the-money markets towards "cheap" by 2-3c in a first run.) Inputs known at 12:00: Binance
spot (12:00), the day's smile (trades 06-10 UTC) and the regime of bar D-1 (closes D 08:00). Days after the level was
already touched (Binance 1-minute data since the window start) are dropped: the market is then resolved in substance.
Trades: sell YES (buy NO) at mid - half-spread, half-spread 0.5c and 1c; fee 0.01 x p x (1 - p); settle on Polymarket's
actual resolution. P&L per $1 payout.
Fair value: lv_touch PDE on the day's Deribit smile interpolated to the market's window end (monthly: every day;
yearly and by-date: Mondays only, to bound compute). Rich/cheap = Polymarket mid - smile fair.

Usage: python3 model/polymarket_bt.py [BTC ETH SOL] [--start 2024-01-01] [--end ...] [--tables-only]
"""
import argparse, json, math, os, re, sys
from collections import Counter
from datetime import date, datetime, timedelta, timezone
import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE); sys.path.insert(0, ROOT)
import smiles as sm                                                                   # noqa: E402
from touchlib import (Minutes, month_end_et, month_start_et, year_end_et, t0_utc, to_ms, touch_lv, fee, dist_bucket,   # noqa: E402
                      dte_bucket, ET, UTC, YEAR)
from backtest_v2 import load_minutes, cluster_stats, DERIVED, REPORTS, REG_ORDER     # noqa: E402
from data_sources import polymarket as pmapi                                          # noqa: E402

MONTHS = pmapi.MONTHS
HALF_SPREADS = (0.005, 0.01)
OBS_HOUR = 12                 # UTC hour of the daily Polymarket observation (see docstring)
STALE_S = 3600                # max age of the price point used


def iso(s):
    if not s: return None
    s = s.replace("Z", "+00:00")
    if len(s) == 10: s += "T00:00:00+00:00"
    try: return datetime.fromisoformat(s)
    except ValueError: return None


def event_window(ev, kind):
    """(window start, window end) as aware UTC datetimes."""
    title = (ev.get("title") or "").lower()
    end = iso(ev.get("endDate")); start_ev = iso(ev.get("startDate")) or iso(ev.get("creationDate"))
    if kind == "monthly":
        mon = next(i + 1 for i, mn in enumerate(MONTHS) if mn in title)
        ref = (end - timedelta(seconds=1)).astimezone(ET) if end else datetime.now(ET)
        ym = re.search(r"\b(20\d\d)\b", title)
        y = int(ym.group(1)) if ym else (ref.year if ref.month >= mon else ref.year - 1)
        d = date(y, mon, 1)
        return month_start_et(d), month_end_et(d)
    if kind == "by-date":
        mt = pmapi.RX_BYDATE.match(title.strip())
        mon, day_ = MONTHS.index(mt.group(2)) + 1, int(mt.group(3))
        ref = (end - timedelta(seconds=1)).astimezone(ET) if end else datetime.now(ET)
        y = int(mt.group(4)) if mt.group(4) else ref.year
        we = datetime(y, mon, day_, 23, 59, 59, tzinfo=ET).astimezone(UTC)
        return (start_ev or we - timedelta(days=90)), we
    ym = re.search(r"before (20\d\d)", title)
    y = int(ym.group(1)) - 1 if ym else int(re.search(r"\b(20\d\d)\b", title).group(1))
    ws = datetime(y, 1, 1, tzinfo=ET).astimezone(UTC)
    if start_ev and start_ev > ws: ws = start_ev
    return ws, year_end_et(y)


def build_markets(coins, start, end):
    rows, logs = [], {}
    for coin in coins:
        evs, log = pmapi.discover(coin, start, end); logs[coin] = log
        for ev in evs:
            kind = pmapi.classify(ev)
            ws, we = event_window(ev, kind)
            if we.date() < start or ws.date() > end: continue
            for m in ev.get("markets", []):
                pm = pmapi.parse_market(m)
                if not pm: continue
                yes, no = pmapi.yes_token(m)
                if not yes: continue
                ms = iso(m.get("startDate")) or iso(m.get("createdAt")) or ws
                rows.append(dict(coin=coin, kind=kind, event=ev.get("slug"), title=ev.get("title"), market_id=m.get("id"),
                                 question=m.get("question"), side=pm[0], level=pm[1], yes_token=yes, no_token=no,
                                 window_start=max(ws, ms).isoformat(), event_start=ws.isoformat(), window_end=we.isoformat(),
                                 market_start=ms.isoformat(), closed=bool(m.get("closed")), resolution=pmapi.resolution(m),
                                 volume=float(m.get("volumeNum") or m.get("volume") or 0)))
    df = pd.DataFrame(rows).drop_duplicates("yes_token")
    return df, logs


def fetch_histories(mk):
    out, methods, mlist = {}, Counter(), []
    for r in mk.itertuples():
        s = datetime.fromisoformat(r.window_start).timestamp() - 2 * 86400
        e = datetime.fromisoformat(r.window_end).timestamp() + 86400
        h, meth = pmapi.price_history(r.yes_token, s, e, hourly=(r.kind == "monthly"))
        out[r.yes_token] = h; methods[meth] += 1; mlist.append(meth)
        if len(mlist) % 100 == 0: print("price histories", len(mlist), "/", len(mk), dict(methods), flush=True)
    return out, methods, mlist


def price_at(hist, t, stale):
    if not hist: return None
    ts = [x[0] for x in hist]
    i = int(np.searchsorted(ts, t, side="right")) - 1
    if i < 0 or t - ts[i] > stale: return None
    return hist[i][1]


def build_panel(mk, hists, methods_by_token, minutes, regimes):
    rows = []
    for r in mk.itertuples():
        h = sorted(hists.get(r.yes_token) or [])
        if not h: continue
        res = "1h" if "3600" in methods_by_token.get(r.yes_token, "3600") else "12h"
        m = minutes.get(r.coin); reg = regimes.get(r.coin, {})
        ws, we = datetime.fromisoformat(r.window_start), datetime.fromisoformat(r.window_end)
        up = r.side == "reach"; B = r.level
        d = ws.date()
        while True:
            t0 = t0_utc(d, OBS_HOUR)
            if t0 >= we: break
            d0 = d; d += timedelta(days=1)
            if t0 < ws: continue
            p = price_at(h, t0.timestamp(), STALE_S)
            if p is None or m is None: continue
            S0 = m.price_at(to_ms(t0))
            if S0 is None: continue
            if m.first_touch(to_ms(ws), to_ms(t0) - 60000, B, up) is not None: continue        # already touched
            fwd = m.first_touch(to_ms(t0), to_ms(we), B, up) if m.last_ts() >= to_ms(we) - 60000 else None
            T = (we - t0).total_seconds() / YEAR
            dist = (B / S0 - 1) * 100
            rows.append(dict(coin=r.coin, kind=r.kind, event=r.event, market_id=r.market_id, side="Reach" if up else "Dip", B=B,
                             date=d0.isoformat(), S0=S0, distance_pct=dist, dist_bucket=dist_bucket(dist), T_days=T * 365,
                             dte_bucket=dte_bucket(T * 365), window_end=r.window_end, p_mid=p, price_res=res, resolution=r.resolution,
                             binance_hit_after=None if m.last_ts() < to_ms(we) - 60000 else fwd is not None,
                             regime=reg.get(d0 - timedelta(days=1)), monday=d0.weekday() == 0))
    return pd.DataFrame(rows)


def fair_spec(spec):
    s = sm.Surface(spec["smile"]); T = spec["T"]
    p_T, how, refit = s.slice_params(T)
    return [dict(key=k, q_lv=touch_lv(p_T, T, spec["S0"], B, up), slice_how=how) for k, B, up in spec["levels"]]


def add_fair(panel, workers=4):
    from multiprocessing import Pool
    specs = []
    for coin, g in panel.groupby("coin"):
        try: sdf = sm.load(coin)
        except FileNotFoundError: continue
        by_date = {d: x.to_dict("records") for d, x in sdf[sdf.fit != "none"].groupby("date")}
        sel = g[(g.kind == "monthly") | g.monday]
        for (d, we, S0), x in sel.groupby(["date", "window_end", "S0"]):
            rows = by_date.get(d)
            if not rows or rows[0]["day_quality"] == "unusable" or not any(r["fit"] == "full" for r in rows): continue
            T = (datetime.fromisoformat(we) - t0_utc(date.fromisoformat(d), OBS_HOUR)).total_seconds() / YEAR
            lv = list({(i, B, sd == "Reach") for i, B, sd in zip(x.index, x.B, x.side)})
            specs.append(dict(smile=rows, T=T, S0=S0, levels=lv))
    q = {}
    with Pool(workers) as pool:
        for n, res in enumerate(pool.imap(fair_spec, specs, chunksize=4), 1):
            for r in res: q[r["key"]] = (r["q_lv"], r["slice_how"])
            if n % 250 == 0: print("fair values", n, "/", len(specs), flush=True)
    panel = panel.copy()
    panel["q_lv"] = [q.get(i, (None, None))[0] for i in panel.index]
    panel["slice_how"] = [q.get(i, (None, None))[1] for i in panel.index]
    return panel


def trades(panel):
    out = []
    # Only events whose whole window has passed (Binance data covers it). In an unfinished event the only markets
    # already resolved are those touched early (YES), so including them would bias P&L down.
    done = panel[panel.resolution.notna() & panel.binance_hit_after.notna()]
    for hs in HALF_SPREADS:
        x = done.copy()
        x["half_spread_c"] = hs * 100
        x["sell_px"] = x.p_mid - hs
        x = x[x.sell_px > 0.001]
        x["pnl"] = x.sell_px - fee(x.sell_px) - x.resolution.astype(float)
        x["rich_vs_smile"] = (x.sell_px - fee(x.sell_px)) > x.q_lv
        out.append(x)
    return pd.concat(out)


def summarise_trades(tr, keys):
    rows = []
    for g, d in tr.groupby(keys, observed=True, sort=False):
        g = g if isinstance(g, tuple) else (g,)
        st = cluster_stats(d.pnl, d.event)
        rows.append(dict(**dict(zip(keys, g)), trades=len(d), markets=d.market_id.nunique(), windows=st["clusters"],
                         pnl_c=st["mean"] * 100, se_c=None if st["se"] is None else st["se"] * 100, t_stat=st["t"], ess=st["ess"],
                         hit_pct=d.resolution.mean() * 100, mid_c=d.p_mid.mean() * 100,
                         worst_window=d.groupby("event").pnl.mean().idxmin(), worst_window_pnl_c=d.groupby("event").pnl.mean().min() * 100))
    return pd.DataFrame(rows)


def summarise_rich(panel, keys):
    x = panel[panel.q_lv.notna()].copy(); x["diff_c"] = (x.p_mid - x.q_lv) * 100
    rows = []
    for g, d in x.groupby(keys, observed=True, sort=False):
        g = g if isinstance(g, tuple) else (g,)
        st = cluster_stats(d.diff_c, d.event)
        rows.append(dict(**dict(zip(keys, g)), obs=len(d), markets=d.market_id.nunique(), windows=st["clusters"],
                         pm_mid_c=d.p_mid.mean() * 100, smile_fair_c=d.q_lv.mean() * 100, rich_c=st["mean"],
                         rich_median_c=d.diff_c.median(), se_c=st["se"], t_stat=st["t"], ess=st["ess"],
                         pct_rich=(d.diff_c > 0).mean() * 100,
                         realised_pct=d.resolution[d.binance_hit_after.notna()].mean() * 100
                         if (d.resolution.notna() & d.binance_hit_after.notna()).any() else None))
    return pd.DataFrame(rows)


def ordered(df, col, order):
    df = df.copy(); df[col] = pd.Categorical(df[col], [o for o in order if o in set(df[col])], ordered=True)
    return df.sort_values([c for c in ("coin", "kind", "half_spread_c", col) if c in df.columns])


def write_tables(panel, meta):
    tr = trades(panel)
    tr.to_parquet(os.path.join(DERIVED, "pm_trades.parquet"), index=False)
    # resolution vs Binance check (markets whose whole window is covered)
    chk = panel[panel.binance_hit_after.notna() & panel.resolution.notna()].groupby("market_id").first()
    agree = float((chk.binance_hit_after.astype(int) == chk.resolution.astype(int)).mean() * 100) if len(chk) else None
    tr2 = tr.copy(); tr2["regime"] = tr2.regime.fillna("No regime")
    allr = tr2.copy(); allr["regime"] = "All"
    both = pd.concat([tr2, allr])
    dists = ["0-5%", "5-10%", "10-15%", "15-20%", "20-30%", ">30%"]
    T = {
        "pm_pnl_by_regime": ordered(summarise_trades(both, ["coin", "kind", "half_spread_c", "regime"]), "regime", REG_ORDER + ["No regime", "All"]),
        "pm_pnl_by_distance": ordered(summarise_trades(tr, ["coin", "kind", "half_spread_c", "side", "dist_bucket"]), "dist_bucket", dists),
        "pm_pnl_rich_only": ordered(summarise_trades(both[both.q_lv.notna() & both.rich_vs_smile], ["coin", "kind", "half_spread_c", "regime"]),
                                    "regime", REG_ORDER + ["No regime", "All"]),
        "pm_pnl_with_fair": ordered(summarise_trades(both[both.q_lv.notna()], ["coin", "kind", "half_spread_c", "regime"]),
                                    "regime", REG_ORDER + ["No regime", "All"]),
    }
    p2 = panel.copy(); p2["regime"] = p2.regime.fillna("No regime"); pa = p2.copy(); pa["regime"] = "All"
    T["pm_rich_by_regime"] = ordered(summarise_rich(pd.concat([p2, pa]), ["coin", "kind", "regime"]), "regime", REG_ORDER + ["No regime", "All"])
    T["pm_rich_by_distance"] = ordered(summarise_rich(panel, ["coin", "kind", "side", "dist_bucket"]), "dist_bucket", dists)
    os.makedirs(REPORTS, exist_ok=True)
    for name, t in T.items(): t.to_csv(os.path.join(REPORTS, f"{name}.csv"), index=False, float_format="%.4g")
    meta.update(panel_rows=int(len(panel)), panel_obs_utc=f"{OBS_HOUR:02d}:00", panel_price_resolution=panel.price_res.value_counts().to_dict()
                if "price_res" in panel else None, resolution_vs_binance_agree_pct=agree, resolution_check_markets=int(len(chk)))
    json.dump(meta, open(os.path.join(DERIVED, "pm_meta.json"), "w"), indent=1)
    print(json.dumps(meta, indent=1))
    return T


def main(coins, start, end, workers=4, tables_only=False):
    if tables_only:
        meta = json.load(open(os.path.join(DERIVED, "pm_meta.json")))
        return write_tables(pd.read_parquet(os.path.join(DERIVED, "pm_panel.parquet")), meta)
    mk, logs = build_markets(coins, start, end)
    os.makedirs(DERIVED, exist_ok=True)
    mk.to_parquet(os.path.join(DERIVED, "pm_markets.parquet"), index=False)
    print("markets", len(mk), mk.groupby(["coin", "kind"]).size().to_dict(), logs, flush=True)
    hists, methods, methods_list = fetch_histories(mk)
    tok_method = {r.yes_token: m for r, m in zip(mk.itertuples(), methods_list)}
    print("price-history methods", dict(methods), flush=True)
    minutes, regimes = {}, {}
    for coin in coins:
        mm, _ = load_minutes(coin, start - timedelta(days=5), end + timedelta(days=40)); minutes[coin] = mm
        rp = os.path.join(DERIVED, f"{coin}_regimes_v2.parquet")
        if os.path.exists(rp):
            rg = pd.read_parquet(rp); regimes[coin] = {date.fromisoformat(d): g for d, g in zip(rg.date, rg.regime)}
    panel = build_panel(mk, hists, tok_method, minutes, regimes)
    print("panel rows", len(panel), "- pricing smile fair values", flush=True)
    panel = add_fair(panel, workers)
    panel.to_parquet(os.path.join(DERIVED, "pm_panel.parquet"), index=False)
    meta = dict(markets=int(len(mk)), by_coin_kind={f"{k[0]} {k[1]}": int(v) for k, v in mk.groupby(["coin", "kind"]).size().items()},
                discovery=logs, price_history_methods=dict(methods), markets_with_history=int(sum(1 for v in hists.values() if v)))
    return write_tables(panel, meta)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("coins", nargs="*", default=["BTC", "ETH", "SOL"])
    ap.add_argument("--start", default="2023-01-01"); ap.add_argument("--end", default=None)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--tables-only", action="store_true", help="rebuild reports/pm_*.csv from the saved panel, no fetching or pricing")
    a = ap.parse_args()
    end = date.fromisoformat(a.end) if a.end else datetime.now(timezone.utc).date() - timedelta(days=1)
    main([c.upper() for c in a.coins], date.fromisoformat(a.start), end, a.workers, a.tables_only)

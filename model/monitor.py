"""
monitor.py - hourly live monitor: prices every live Polymarket "What price will <coin> hit" ladder off Deribit's
current option smile, applies the two hurdles, classifies the vol regime, and writes JSON for the static site.
Best bets follow the coin's regime (config best_bet_rules): in Stressed, YES bid - taker fee - smile fair >= 1c, with
no vol view (the rule picked by reports/view_free_rules.md); in other regimes, both hurdles and a view edge >= min_edge_c.
Read-only public endpoints (www.deribit.com, gamma-api.polymarket.com, clob.polymarket.com for the paper book's order
books); no keys, no orders.

Per coin:
  1. Deribit option book summaries (one call per currency): mark iv, bid/ask and forward for every expiry.
  2. Polymarket Gamma /public-search (active events): live ladders and each market's YES best bid / ask (reported).
  3. Ladders sharing a window end are priced together on the first Deribit expiry at or after that window end with
     enough two-sided OTM quotes, by lv_touch.run: SVI fits to mark / bid / ask vols (no-butterfly penalty), Dupire
     local vol, Crank-Nicolson one-touch, greeks, both sides of every market, cross-ladder arbitrages, and the two
     hurdles for selling (buying NO): market hurdle bid >= local-vol fair; view hurdle bid - q_view - fee - wick > 0,
     with q_view = the smile scaled to the view vol (skew kept) and fragility at view -/+ 10 vols.
  4. View vol: config/monitor.json, or by default the HAR realised-vol forecast (derived, Deribit perp daily bars).
  5. Markets already touched since they started (Deribit perp 1-hour bars, 1-minute bars for a market's first partial
     hour) are flagged and left out of every ranking. Polymarket resolves on Binance spot 1-minute candles, which can
     differ from the perp by the basis: when the perp crossed a level but the market still trades below 90c, it is
     priced, flagged as a near touch, and kept out of the best-bets list.
Regime: regime_core rules (unchanged, BTC rules for every coin) on the last complete Deribit perp daily bar, with DVOL
(BTC, ETH) or the 30-day ATM vol (SOL: history from data/smiles/SOL.parquet plus data/live/atm30_<COIN>.csv, which
this job appends once a day).
Outputs (site/data/): latest.json, regime.json, history.json, backtest.json (summary of reports/ CSVs), paper.json
(the paper book, model/paper.py, whose logs go to data/paper/). latest.json["changes"][*]["text"] is the alert line.
Coins are priced in parallel processes (MONITOR_WORKERS=1 for one).

Usage: python3 model/monitor.py [--coins BTC ETH SOL] [--out site/data] [--config config/monitor.json] [--paper-dir DIR]
"""
import argparse, json, math, os, re, sys, time, traceback
from datetime import date, datetime, timedelta, timezone
import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE); sys.path.insert(0, ROOT)
import lv_touch as lt                                                     # noqa: E402
import paper                                                              # noqa: E402
import regime_core as rc                                                  # noqa: E402
from data_sources.http import Client                                     # noqa: E402
from data_sources import deribit as dapi, polymarket as pmapi            # noqa: E402

DERIBIT = "https://www.deribit.com/api/v2/public/"
GAMMA = "https://gamma-api.polymarket.com"
NAMES = {"BTC": "Bitcoin", "ETH": "Ethereum", "SOL": "Solana"}
DAY_MS = 86400000
YEAR = 365.0 * 86400.0
LIVE_DIR = os.path.join(ROOT, "data", "live")
_d = Client("deribit-live", min_interval=0.15)
_g = Client("gamma-live", min_interval=0.25)
_c = Client("clob-live", min_interval=0.25)

MON = pmapi.MON
RX_WEEKLY = re.compile(rf"^what price will (bitcoin|ethereum|solana) hit ({MON}) (\d{{1,2}})\s*[-–]\s*(?:({MON}) )?(\d{{1,2}})(?:, (20\d\d))?\??$")
RX_DAILY = re.compile(rf"^what price will (bitcoin|ethereum|solana) hit on ({MON}) (\d{{1,2}})(?:, (20\d\d))?\??$")


REGIMES = ["Stressed", "Trending down", "Trending up", "Post-shock decay", "Calm"]


def best_rule(regime, cfg):
    """How best bets are chosen in this regime: config best_bet_rules[regime], else the two hurdles.
    Returns dict(rule='market_edge' | 'two_hurdles', min_edge_c, max_days, tested_kinds, label, name, detail, backtest):
    name is the plain statement shown on the page, backtest the id of its backtest in BACKTESTS (or None)."""
    r = (cfg.get("best_bet_rules") or {}).get(regime or "")
    if r and r.get("rule") == "market_edge":
        m, md = float(r["min_edge_c"]), r.get("max_days")
        return dict(rule="market_edge", min_edge_c=m, max_days=md, tested_kinds=r.get("tested_kinds"), backtest=r.get("backtest"),
                    label=f"{regime}: bid − fee − fair ≥ {m:g}c" + (f", ≤ {md:g} days left" if md else ""),
                    name=f"Sell YES where bid − taker fee − smile fair ≥ {m:g}c" + (f" and the window ends within {md:g} days" if md else ""),
                    detail="No vol view and no wick allowance: the edge is measured against the Deribit smile's "
                           "local-vol fair value." + (" Reach and dip markets alike, with no direction filter." if md else ""))
    m = float(cfg["min_edge_c"])
    return dict(rule="two_hurdles", min_edge_c=m, max_days=None, tested_kinds=None, backtest=None,
                label=f"two hurdles, view edge ≥ {m:g}c",
                name=f"Two hurdles: bid ≥ smile fair, and bid − view fair − fee − wick ≥ {m:g}c",
                detail="The view fair prices the smile at the HAR realised-vol forecast (or your view in "
                       "config/monitor.json), skew kept.")


def apply_best_rule(d, rule, near_touch, days_left=None, kind=None):
    """Set best_bet, best_rule, best_edge_c, best_ret_pct_day and rule_note on a market row that has hurdle fields.
    market_edge (backtested in reports/view_free_rules.md and reports/trend_rules.md): YES bid - taker fee - smile fair
    >= min edge, and, when max_days is set, the window ends within max_days; no vol view, no wick allowance.
    two_hurdles: both hurdles pass and the view edge (net of fee and wick) >= min edge.
    rule_note flags a ladder kind the rule's backtest never covered (tested_kinds), e.g. weekly ladders."""
    if rule["rule"] == "market_edge":
        e, md = d["market_edge_c"], rule.get("max_days")
        ok_e = e >= rule["min_edge_c"] - 1e-9
        ok_t = md is None or (days_left is not None and days_left <= md + 1e-9)
        ok = ok_e and ok_t
        d["best_edge_c"], d["best_ret_pct_day"] = e, d["market_ret_pct_day"]
        why = ("passes" if ok else "below" if not ok_e else
               f"window ends in {days_left:.1f} days, over {md:g}" if days_left is not None else "window length unknown")
        d["status"] = f"{rule['label']}: {why} (view hurdle not used in this regime)"
    else:
        e = d["edge_view_c"]; ok = d["pass_both"] and e >= rule["min_edge_c"]
        d["best_edge_c"], d["best_ret_pct_day"] = e, d["ret_pct_day"]
    tk = rule.get("tested_kinds")
    d["rule_note"] = f"rule untested on {kind} ladders" if tk and kind and kind not in tk else None
    d["best_bet"] = bool(ok and not near_touch)
    d["best_rule"] = rule["label"]
    return d


def iso(s):
    if not s: return None
    s = s.replace("Z", "+00:00")
    if len(s) == 10: s += "T00:00:00+00:00"
    try:
        d = datetime.fromisoformat(s)
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def r2(x, n=2):
    if x is None: return None
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return None if not math.isfinite(x) else round(x, n)


def kind_of(title):
    t = (title or "").strip().lower()
    if pmapi.RX_MONTHLY.match(t): return "monthly"
    if pmapi.RX_YEARLY.match(t): return "yearly"
    if pmapi.RX_BYDATE.match(t): return "by-date"
    if RX_WEEKLY.match(t): return "weekly"
    if RX_DAILY.match(t): return "daily"
    return None


# ---------------------------------------------------------------- Deribit
def deribit_chain(coin):
    """{expiry datetime: [dict(K, cp, mark_iv, bid, ask, F)]} from one book-summary call (reported)."""
    A = dapi.COINS[coin]
    res = _d.get(DERIBIT + "get_book_summary_by_currency", dict(currency=A["currency"], kind="option"))["result"]
    out = {}
    for r in res:
        n = r.get("instrument_name", "")
        if not n.startswith(A["prefix"]): continue
        pi = dapi.parse_instrument(n)
        if not pi: continue
        exp, K, cp = pi
        out.setdefault(exp, []).append(dict(K=K, cp=cp, mark_iv=r.get("mark_iv"), bid=r.get("bid_price"), ask=r.get("ask_price"),
                                            F=r.get("underlying_price")))
    return out


def otm_quotes(opts):
    """Two-sided OTM quotes [K, cp, mark_iv, bid, ask] and the forward (median underlying) for one expiry."""
    Fs = [o["F"] for o in opts if o.get("F")]
    if not Fs: return None, []
    F = float(np.median(Fs)); otm = []
    for o in opts:
        if not (o.get("bid") and o.get("ask") and o.get("mark_iv")): continue
        if (o["cp"] == "P" and o["K"] < F) or (o["cp"] == "C" and o["K"] >= F):
            otm.append([o["K"], o["cp"], float(o["mark_iv"]), float(o["bid"]), float(o["ask"])])
    otm.sort()
    return F, otm


def atm_vol(opts):
    """ATM mark vol (%) at k = 0, interpolated in log-moneyness across OTM marks."""
    F, otm = None, []
    Fs = [o["F"] for o in opts if o.get("F")]
    if not Fs: return None
    F = float(np.median(Fs))
    pts = sorted((math.log(o["K"] / F), float(o["mark_iv"])) for o in opts
                 if o.get("mark_iv") and ((o["cp"] == "P" and o["K"] < F) or (o["cp"] == "C" and o["K"] >= F)))
    if len(pts) < 2: return None
    k, v = zip(*pts)
    if not (k[0] <= 0 <= k[-1]): return None
    return float(np.interp(0.0, k, v))


def atm30(chain, now):
    """30-day ATM vol (%) from total variance interpolated linearly in maturity between bracketing expiries (derived;
    flat vol beyond the listed range, labelled)."""
    pts = []
    for exp, opts in chain.items():
        T = (exp - now).total_seconds() / YEAR
        if T * 365 < 2: continue
        v = atm_vol(opts)
        if v: pts.append((T, (v / 100) ** 2 * T))
    if not pts: return None, "none"
    pts.sort(); T30 = 30 / 365
    for (t0, w0), (t1, w1) in zip(pts, pts[1:]):
        if t0 <= T30 <= t1:
            w = w0 + (w1 - w0) * (T30 - t0) / (t1 - t0)
            return math.sqrt(w / T30) * 100, "interpolated"
    t, w = min(pts, key=lambda p: abs(p[0] - T30))
    return math.sqrt(w / t) * 100, "extrapolated (flat vol)"


def perp_ticker(coin):
    r = _d.get(DERIBIT + "ticker", dict(instrument_name=dapi.COINS[coin]["perp"]))["result"]
    return dict(index=r.get("index_price"), mark=r.get("mark_price"))


def perp_bars(coin, start, end, resolution="60"):
    """Deribit perp bars (ts, high, low) from start to end (reported): 1-hour bars in 30-day chunks, or 1-minute bars."""
    inst = dapi.COINS[coin]["perp"]; frames = []
    t, stop = int(start.timestamp() * 1000), int(end.timestamp() * 1000)
    step = 30 * DAY_MS if resolution == "60" else DAY_MS // 2
    while t < stop:
        e = min(stop, t + step)
        res = _d.get(DERIBIT + "get_tradingview_chart_data", dict(instrument_name=inst, start_timestamp=t, end_timestamp=e,
                                                                   resolution=resolution))["result"]
        if res.get("ticks"): frames.append(pd.DataFrame(dict(ts=res["ticks"], high=res["high"], low=res["low"])))
        t = e
    if not frames: return pd.DataFrame(columns=["ts", "high", "low"])
    return pd.concat(frames).drop_duplicates("ts").sort_values("ts").reset_index(drop=True)


# ---------------------------------------------------------------- Polymarket
def live_ladders(coin, kinds):
    """Active ladder events for a coin, classified by title. Each: dict(slug, title, kind, start, end, markets)."""
    name = NAMES[coin]; seen = {}
    for page in range(1, 6):
        res = _g.get(f"{GAMMA}/public-search", params=dict(q=f"What price will {name} hit", page=page, limit_per_type=50,
                                                           events_status="active"))
        evs = res.get("events") or []
        for e in evs:
            k = kind_of(e.get("title"))
            if k and k in kinds and not e.get("closed") and e.get("slug", "").startswith(f"what-price-will-{name.lower()}-hit"):
                seen[e["slug"]] = e
        if not evs or not (res.get("pagination") or {}).get("hasMore"): break
    out = []
    for slug, e in seen.items():
        if not e.get("markets"):                      # search results can omit markets: fetch the event
            got = _g.get(f"{GAMMA}/events", params=dict(slug=slug))
            e = got[0] if got else e
        # Window: event start to event end (Gamma endDate = 00:00 ET after the last day). Markets added later, and
        # re-listed levels, count "from the creation of this market" (their rules), i.e. from their own startDate.
        kind = kind_of(e.get("title")); end = iso(e.get("endDate")); start = iso(e.get("startDate"))
        if end is None: continue
        out.append(dict(slug=slug, title=e.get("title"), kind=kind, start=start, end=end, markets=e.get("markets") or []))
    return out


def market_rows(ladder, now):
    rows = []
    for m in ladder["markets"]:
        pm = pmapi.parse_market(m)
        if not pm: continue
        side, B = pm
        ms = iso(m.get("startDate")) or iso(m.get("createdAt")) or ladder["start"]
        counts_from = max(ladder["start"], ms) if ladder["start"] else ms
        bid, ask = m.get("bestBid"), m.get("bestAsk")
        try:
            outs, toks = json.loads(m.get("outcomes") or "[]"), json.loads(m.get("clobTokenIds") or "[]")
            yes_token = toks[outs.index("Yes")] if "Yes" in outs and len(toks) == len(outs) else None
        except (TypeError, ValueError):
            yes_token = None
        fs = m.get("feeSchedule") or {}
        rows.append(dict(event=ladder["slug"], side=side, B=float(B), counts_from=counts_from, closed=bool(m.get("closed")),
                         market_id=str(m.get("id") or ""), yes_token=yes_token,
                         fee_schedule=(f"{fs.get('rate')}/{fs.get('exponent')}/{'taker' if fs.get('takerOnly') else 'all'}" if fs else None),
                         bid=None if bid is None else float(bid), ask=None if ask is None else float(ask),
                         liquidity=float(m.get("liquidityNum") or m.get("liquidity") or 0),
                         volume=float(m.get("volumeNum") or m.get("volume") or 0), question=m.get("question"),
                         url=f"https://polymarket.com/event/{ladder['slug']}"))
    return rows


# ---------------------------------------------------------------- regime
def implied_history(coin, now):
    """{date: implied vol %} and a label. BTC/ETH: DVOL daily closes. SOL: smile ATM30 history + live log."""
    if coin in ("BTC", "ETH"):
        dv = dapi.dvol_daily(coin, now - timedelta(days=520), now + timedelta(days=1))
        return {datetime.fromtimestamp(t / 1000, tz=timezone.utc).date(): float(c) for t, c in zip(dv.ts, dv.close)}, \
            f"Deribit {coin} DVOL (1D close, reported)"
    imp = {}
    p = os.path.join(ROOT, "data", "smiles", f"{coin}.parquet")
    if os.path.exists(p):
        df = pd.read_parquet(p, columns=["date", "atm30_iv"])
        for d, v in df.groupby("date").atm30_iv.first().dropna().items(): imp[date.fromisoformat(d)] = float(v)
    lp = os.path.join(LIVE_DIR, f"atm30_{coin}.csv")
    if os.path.exists(lp):
        for r in pd.read_csv(lp).itertuples(): imp[date.fromisoformat(r.date)] = float(r.atm30)
    return imp, f"{coin} 30-day ATM vol from Deribit smiles (derived; Step 1 history + this job's daily log)"


def log_atm30(coin, value, now):
    """Append today's 30-day ATM vol once per UTC day, on the first run at or after 08:00 UTC."""
    if value is None or now.hour < 8: return
    os.makedirs(LIVE_DIR, exist_ok=True)
    p = os.path.join(LIVE_DIR, f"atm30_{coin}.csv")
    df = pd.read_csv(p) if os.path.exists(p) else pd.DataFrame(columns=["date", "atm30"])
    d = now.date().isoformat()
    if d in set(df.date.astype(str)): return
    df = pd.concat([df, pd.DataFrame([dict(date=d, atm30=round(value, 3))])])
    df.to_csv(p, index=False)


def regime(coin, now, live_atm30):
    day0 = now.replace(hour=0, minute=0, second=0, microsecond=0)          # day-aligned windows reuse the bar cache
    perp = dapi.perp_daily(coin, day0 - timedelta(days=520), day0 + timedelta(days=2))
    now_ms = int(now.timestamp() * 1000)
    bars = perp[perp.ts + DAY_MS <= now_ms].reset_index(drop=True)          # complete bars only
    ts = bars.ts.to_numpy(np.int64); gaps = np.where(np.diff(ts) != DAY_MS)[0]
    if len(gaps): bars = bars.iloc[gaps[-1] + 1:].reset_index(drop=True)
    imp, label = implied_history(coin, now)
    dates = [datetime.fromtimestamp(t / 1000, tz=timezone.utc).date() for t in bars.ts]
    filled = []
    for d in dates[-10:]:                                                     # recent gaps: carry the last value forward
        if d not in imp:
            prev = [imp[x] for x in sorted(imp) if x < d]
            val = live_atm30 if (d == dates[-1] and coin == "SOL" and live_atm30) else (prev[-1] if prev else None)
            if val is not None: imp[d] = val; filled.append(d.isoformat())
    f = rc.features(bars.ts.to_numpy(np.int64), bars.high.to_numpy(float), bars.low.to_numpy(float), bars.close.to_numpy(float), imp)
    i = f["N"] - 1
    cur = dict(bar_date=f["dates"][i].isoformat(), bar_close_utc=(datetime.combine(f["dates"][i], datetime.min.time(), timezone.utc)
                                                                  + timedelta(days=1, hours=8)).strftime("%Y-%m-%dT%H:%MZ"),
               regime=f["REG"][i], close=r2(f["cl"][i]), implied=r2(f["iv"][i]), har=r2(f["HAR"][i]), vrp=r2(f["VRP"][i]),
               ratio=r2(f["RATIO"][i], 3), dd30=r2(f["DD30"][i]), ru30=r2(f["RU30"][i]), implied_pct=r2(f["DPCT"][i], 1),
               rv30=r2(f["RV30"][i]), pk30=r2(f["PK30"][i]), implied_source=label, implied_filled_days=filled)
    n = min(f["N"], 400)
    hist = dict(date=[d.isoformat() for d in f["dates"][-n:]], regime=f["REG"][-n:], close=[r2(x) for x in f["cl"][-n:]],
                implied=[r2(x) for x in f["iv"][-n:]], har=[r2(x) for x in f["HAR"][-n:]], vrp=[r2(x) for x in f["VRP"][-n:]])
    return cur, hist


# ---------------------------------------------------------------- pricing
def choose_expiry(chain, window_end, min_quotes):
    """First expiry at or after the window end with enough two-sided OTM quotes."""
    for exp in sorted(e for e in chain if e >= window_end):
        F, otm = otm_quotes(chain[exp])
        if F and len(otm) >= min_quotes: return exp, F, otm
    return None, None, []


def price_group(coin, end, ladders, chain, now, view, wick, cfg, touched):
    exp, F, otm = choose_expiry(chain, end, cfg["min_otm_quotes"])
    if exp is None: return None, f"no Deribit expiry at or after {end:%Y-%m-%d %H:%M} UTC with {cfg['min_otm_quotes']} two-sided OTM quotes"
    pm = []
    for lad in ladders:
        for r in lad["rows"]:
            if r["closed"] or r["bid"] is None or r["ask"] is None or r["key"] in touched: continue
            if not (0 < r["bid"] <= r["ask"] < 1): continue
            pm.append([lad["slug"], r["side"], r["B"], r["counts_from"].date().isoformat(), r["bid"], r["ask"], r["liquidity"]])
    if not pm: return None, "no open two-sided markets"
    snap = dict(asof_utc=now.strftime("%Y-%m-%dT%H:%M:%SZ"), window_end_utc=end.strftime("%Y-%m-%dT%H:%M:%SZ"),
                deribit_expiry_utc=exp.strftime("%Y-%m-%dT%H:%M:%SZ"), forward=F, deribit_otm=otm, polymarket=pm,
                taker_fee_rate=cfg["taker_fee_rate"], asset=coin, price_unit=dapi.COINS[coin]["unit"], wick_pct=wick,
                view_vol_pct=view)
    rows, ideas, arbs, calib, srow, nosell = lt.run(snap, None, "", max_steps=cfg["max_pde_steps"])
    code = exp.strftime("%d%b%y").upper().lstrip("0")
    return dict(expiry=exp, code=code, F=F, n_quotes=len(otm), rows=rows, ideas=ideas, arbs=arbs, srow=srow, nosell=nosell), None


def coin_block(coin, cfg, now):
    errors = []
    chain = deribit_chain(coin)
    tick = perp_ticker(coin)
    a30, a30_how = atm30(chain, now)
    log_atm30(coin, a30, now)
    try:
        reg_cur, reg_hist = regime(coin, now, a30)
    except Exception as e:                                                 # keep pricing even if the regime fails
        reg_cur, reg_hist = dict(regime=None, error=str(e)), None; errors.append(f"regime: {e}")
    view = cfg["view_vol_pct"].get(coin)
    view_src = "config/monitor.json (your view)"
    if view is None:
        view = reg_cur.get("har"); view_src = "HAR realised-vol forecast, Deribit perp daily bars (derived)"
    wick = float(cfg["wick_pct"].get(coin, lt.ASSETS[coin]["wick"]))

    ladders = [l for l in live_ladders(coin, set(cfg["kinds"])) if l["end"] > now]
    starts = []
    for lad in ladders:
        allrows = market_rows(lad, now)
        lad["rows"] = [r for r in allrows if not r["closed"]]               # resolved markets are dropped
        lad["n_closed"] = len(allrows) - len(lad["rows"])
        for r in lad["rows"]:
            r["key"] = f"{lad['slug']}|{'R' if r['side'] == 'reach' else 'D'}{r['B']}"     # same key as lv_touch.run
            if r["counts_from"] is None: r["counts_from"] = now
            starts.append(r["counts_from"])
    # touched since each market started: Deribit perp 1-hour bars that start at or after the market's start, plus
    # 1-minute bars for the partial first hour (a move just before a re-listing must not count)
    touched = {}
    if starts:
        hb = perp_bars(coin, min(starts) - timedelta(hours=1), now)
        mins = {}
        for st in {s.replace(second=0, microsecond=0) for s in starts}:
            nxt = st.replace(minute=0) + timedelta(hours=1)
            if st.minute: mins[st] = perp_bars(coin, st, min(nxt, now), "1")
        for lad in ladders:
            for r in lad["rows"]:
                st = r["counts_from"].replace(second=0, microsecond=0); t0 = int(st.timestamp() * 1000)
                w = pd.concat([hb[hb.ts >= t0], mins.get(st, hb.iloc[:0])])
                if w.empty: continue
                hi, lo = float(w.high.max()), float(w.low.min())
                r["window_high"], r["window_low"] = hi, lo
                over = (hi / r["B"] - 1) * 100 if r["side"] == "reach" else (1 - lo / r["B"]) * 100
                if over < 0: continue
                # The perp crossed the level. Polymarket resolves on Binance spot, which can differ from the perp by the basis:
                # if the market still trades below 90c, Binance has not touched: price it, flagged as a near touch.
                if r["bid"] is not None and r["bid"] < 0.9: r["near_touch_pct"] = over
                else: touched[r["key"]] = True

    groups = {}
    for lad in ladders:
        if lad["start"] and lad["start"] > now: continue                    # window not open yet: not priceable from now
        groups.setdefault(lad["end"], []).append(lad)
    out_ladders, ideas_all, arbs_all, best = [], [], [], []
    rule = best_rule(reg_cur.get("regime"), cfg)
    for end, lads in sorted(groups.items()):
        try:
            res, err = price_group(coin, end, lads, chain, now, view, wick, cfg, touched)
        except Exception as e:
            res, err = None, f"pricing failed: {e}"; traceback.print_exc()
        if err: errors.append(f"{', '.join(l['slug'] for l in lads)}: {err}")
        rows_by = {r["key"]: r for r in (res["rows"] if res else [])}
        ns_by = {n["key"]: n for n in (res["nosell"] if res else [])}
        for lad in lads:
            mk = []; days_left = (lad["end"] - now).total_seconds() / 86400
            for r in sorted(lad["rows"], key=lambda r: (r["side"] != "reach", -r["B"] if r["side"] == "reach" else r["B"])):
                k = r["key"]; pr = rows_by.get(k); ns = ns_by.get(k)
                status = ("touched on Deribit perp (Polymarket not yet resolved)" if k in touched
                          else "no two-sided quote" if pr is None else ns["status"] if ns else "outside 0.3c-99.7c")
                d = dict(key=k, side="Reach" if r["side"] == "reach" else "Dip", level=r["B"], label=lt.fmt_level(r["B"]),
                         counts_from=r["counts_from"].strftime("%Y-%m-%d"), bid_c=r2(None if r["bid"] is None else r["bid"] * 100),
                         ask_c=r2(None if r["ask"] is None else r["ask"] * 100), liquidity=r2(r["liquidity"], 0),
                         volume=r2(r["volume"], 0), touched=k in touched, status=status,
                         window_high=r2(r.get("window_high")), window_low=r2(r.get("window_low")),
                         perp_crossed_by_pct=r2(r.get("near_touch_pct"), 2), market_id=r.get("market_id"),
                         yes_token=r.get("yes_token"), fee_schedule=r.get("fee_schedule"))
                if pr:
                    d.update(distance_pct=pr["distance_pct"], fair_c=pr["lv_fair_c"], fair_lo_c=pr["lv_lo_c"], fair_hi_c=pr["lv_hi_c"],
                             mid_minus_fair_c=pr["mispricing_c"], touch_iv=pr["touch_iv"], deribit_iv_at_level=pr["deribit_iv_at_barrier"],
                             delta_c_1pct=pr["delta_c_1pct"], gamma_c_1pct=pr["gamma_c_1pct"], vega_c=pr["vega_c"], theta_c_day=pr["theta_c_day"])
                if ns:
                    d.update(q_view_c=ns["q_view_c"], q_view_dn10_c=ns["q_view_dn10_c"], q_view_up10_c=ns["q_view_up10_c"],
                             fee_c=ns["fee_c"], wick_c=ns["wick_c"], market_margin_c=ns["market_margin_c"], edge_view_c=ns["edge_view_c"],
                             edge_dn10_c=ns["edge_dn10_c"], edge_up10_c=ns["edge_up10_c"], capital_c=ns["capital_c"],
                             ret_pct=ns["ret_pct"], ret_pct_day=ns["ret_pct_day"], pass_market=ns["pass_market"], pass_view=ns["pass_view"],
                             pass_both=ns["pass_both"], robust=ns["robust"])
                    # market edge: YES bid - taker fee - local-vol fair (no view), and its return on capital per day
                    d["market_edge_c"] = r2(ns["bid_c"] - ns["fee_c"] - ns["fair_c"], 3)
                    d["market_ret_pct_day"] = r2(d["market_edge_c"] / ns["capital_c"] * 100 / max(days_left, 1e-6), 3)
                    # best bet: the regime's rule (config best_bet_rules; default two hurdles), never a near touch
                    apply_best_rule(d, rule, "near_touch_pct" in r, days_left, lad["kind"])
                    if d["best_bet"]:
                        best.append(dict(coin=coin, ladder=lad["title"], kind=lad["kind"], event=lad["slug"], url=r["url"],
                                         window_end=lad["end"].strftime("%Y-%m-%dT%H:%M:%SZ"), days_left=r2(days_left, 3), **d))
                mk.append(d)
            days = (lad["end"] - now).total_seconds() / 86400
            out_ladders.append(dict(event=lad["slug"], title=lad["title"], kind=lad["kind"], url=f"https://polymarket.com/event/{lad['slug']}",
                                    window_start=lad["start"].strftime("%Y-%m-%dT%H:%MZ") if lad["start"] else None,
                                    window_end=lad["end"].strftime("%Y-%m-%dT%H:%MZ"), days_left=r2(days, 2),
                                    deribit_expiry=res["code"] if res else None,
                                    expiry_after_window_h=r2((res["expiry"] - lad["end"]).total_seconds() / 3600, 1) if res else None,
                                    forward=r2(res["F"]) if res else None, otm_quotes=res["n_quotes"] if res else None,
                                    atm_iv=res["srow"]["atm_iv"] if res else None, calib_rmse_pts=res["srow"]["calib_rmse_pts"] if res else None,
                                    passes_both=sum(1 for m in mk if m.get("pass_both")),
                                    near_best=sum(1 for m in mk if not m.get("best_bet") and (m.get("best_edge_c") or 0) > 0
                                                  and (m.get("pass_both") if rule["rule"] != "market_edge" else
                                                       days_left <= (rule.get("max_days") or 1e9) + 1e-9)),
                                    best_bets=sum(1 for m in mk if m.get("best_bet")), closed_markets=lad["n_closed"], markets=mk))
        if res:
            ideas_all += [dict(coin=coin, **i) for i in res["ideas"][:30]]
            arbs_all += [dict(coin=coin, **a) for a in res["arbs"]]
    best.sort(key=lambda d: -(d.get("best_ret_pct_day") or 0))
    return dict(index=r2(tick["index"], 4), perp_mark=r2(tick["mark"], 4), atm30=r2(a30), atm30_how=a30_how, view_vol=r2(view),
                view_source=view_src, wick_pct=wick, regime=reg_cur, best_rule=rule, ladders=out_ladders, best=best,
                ideas=sorted(ideas_all, key=lambda i: -i["edge_per_risk"])[:40], arbs=arbs_all, errors=errors), reg_hist


# ---------------------------------------------------------------- backtest summary for the site
GH_REPORTS = "https://github.com/tm01001/strat_dev/blob/main/reports/"
# Backtests of the live rules (config best_bet_rules[...]["backtest"]): the rule's own trades on Polymarket monthly
# ladders at mid - 1c (P&L per $1, t clustered by month).
BACKTESTS = {
    "R3c:stressed": dict(table="vf_by_rule.csv", rule="R3c", where={"regime_filter": "stressed"},
                         report="view_free_rules.md", days="Stressed days"),
    "E14:trend": dict(table="trend_by_rule.csv", rule="E14", where={"direction": "Both trends"},
                      report="trend_rules.md", days="trending days, up and down"),
}
# $10,000 accounts (1% of the account per signal, no leverage) that run exactly a given set of live rules, keyed by
# the sorted backtest ids joined with "+".
BOOKS = {
    "R3c:stressed": dict(table="vf_equity_summary.csv", rule="R3c", where={"regime_filter": "stressed"},
                         report="view_free_rules.md", label="the Stressed rule"),
    "E14:trend+R3c:stressed": dict(table="trend_equity_summary.csv", rule="E14", where={"book": "live book"},
                                   report="trend_rules.md", label="the Stressed and trending rules together"),
}


def _rows(R, spec):
    try:
        t = pd.read_csv(os.path.join(R, spec["table"]))
    except OSError:
        return None
    t = t[t["rule"] == spec["rule"]]
    for k, v in spec["where"].items(): t = t[t[k] == v]
    return t


def _num(v, d=2):
    return None if v is None or pd.isna(v) else round(float(v), d)


def strategy_backtest(R, sid):
    """A live rule's backtest by coin from its results table (BACKTESTS[sid]): monthly ladders at mid - 1c."""
    spec = BACKTESTS.get(sid)
    if spec is None: return dict(id=sid, by_coin={})
    out = dict(id=sid, report_url=GH_REPORTS + spec["report"], days=spec["days"],
               sample="Polymarket monthly ladders settling Dec 2024 - Nov 2026, filled at mid - 1c", by_coin={})
    t = _rows(R, spec)
    if t is None: return out
    t = t[(t["kind"] == "monthly") & (t["half_spread_c"] == 1)]
    for coin in ["BTC", "ETH", "SOL", "All coins"]:
        a = t[t["coin"] == coin]
        if a.empty: continue
        a = a.iloc[0]
        out["by_coin"][coin] = dict(trades=int(a["trades"]), months=int(a["clusters"]), pnl_c=_num(a["pnl_c"]),
                                    t_stat=_num(a["t_stat"]), hit_pct=_num(a["hit_pct"], 1))
    return out


def book_backtest(R, key):
    """The $10,000 account that runs exactly the live rules (BOOKS[key]), by coin; None if that set was never run."""
    spec = BOOKS.get(key)
    if spec is None: return None
    t = _rows(R, spec)
    if t is None or t.empty: return None
    out = dict(id=key, label=spec["label"], report_url=GH_REPORTS + spec["report"], by_coin={})
    for coin in ["BTC", "ETH", "SOL", "All coins"]:
        b = t[t["coin"] == coin]
        if b.empty: continue
        b = b.iloc[0]
        out["by_coin"][coin] = dict(final_usd=_num(b["final_usd"], 0), years=_num(b["years"]), ann_return_pct=_num(b["ann_return_pct"], 1),
                                    sharpe=_num(b["sharpe"]), max_drawdown_pct=_num(b["max_drawdown_pct"], 1))
    return out


def backtest_json(cfg=None):
    R = os.path.join(ROOT, "reports")
    def rows(name, q=None, cols=None):
        p = os.path.join(R, name)
        if not os.path.exists(p): return []
        df = pd.read_csv(p)
        if q is not None: df = df.query(q)
        if cols: df = df[[c for c in cols if c in df.columns]]
        return json.loads(df.to_json(orient="records", double_precision=4))
    c3 = ["coin", "set", "regime", "side", "trades", "months", "ess", "pnl_c", "se_c", "t_stat", "hit_pct", "premium_c",
          "worst_month", "worst_month_pnl_c", "pnl_flat_c", "lv_minus_flat_c", "lv_minus_atm_c"]
    c4 = ["coin", "kind", "regime", "side", "dist_bucket", "trades", "windows", "ess", "pnl_c", "se_c", "t_stat", "hit_pct", "mid_c",
          "obs", "pm_mid_c", "smile_fair_c", "rich_c", "realised_pct"]
    ids = sorted({r["backtest"] for r in ((cfg or {}).get("best_bet_rules") or {}).values() if r.get("backtest")})
    strategies = {i: strategy_backtest(R, i) for i in ids}
    live_book = book_backtest(R, "+".join(ids)) if ids else None
    return dict(report_url="https://github.com/tm01001/strat_dev/blob/main/reports/backtest_v2.md", strategies=strategies, live_book=live_book,
                period="trade days 21 Nov 2024 - 30 Nov 2026 (Step 3); Polymarket events ending by 30 Nov 2026 (Step 4)",
                step3_by_regime=rows("v2_by_regime.csv", cols=c3), step3_by_regime_side=rows("v2_by_regime_side.csv", cols=c3),
                step3_by_dte=rows("v2_by_dte.csv", cols=c3 + ["dte_bucket"]),
                pm_pnl_by_regime=rows("pm_pnl_by_regime.csv", "kind == 'monthly' and half_spread_c == 1", c4),
                pm_pnl_rich_only=rows("pm_pnl_rich_only.csv", "kind == 'monthly' and half_spread_c == 1", c4),
                pm_rich_by_distance=rows("pm_rich_by_distance.csv", "kind == 'monthly'", c4))


# ---------------------------------------------------------------- paper book and alerts
def gamma_get(url, params):
    return _g.get(url, params=params)


def clob_post(url, body, tries=4):
    """POST to Polymarket's CLOB (read-only /books), with backoff on 429 / 5xx / network errors."""
    for i in range(tries):
        try:
            r = _c.s.post(url, json=body, timeout=30)
            if r.status_code == 200: return r.json()
            if r.status_code != 429 and r.status_code < 500: r.raise_for_status()
        except Exception:
            if i == tries - 1: raise
        time.sleep(2 ** i)
    raise RuntimeError(f"gave up after {tries} attempts: POST {url}")


def alert_text(c):
    """One plain line per change, for alerts (Telegram, step 9, reads latest.json["changes"][*]["text"])."""
    t = c.get("type")
    if t == "new best bet":
        return (f"{c['coin']} new best bet: sell YES {c['market']} ({c['ladder']}) at {c.get('bid_c')}c, smile fair "
                f"{c.get('fair_c')}c, edge {c.get('edge_c')}c [{c.get('rule')}]" + (f" ({c['rule_note']})" if c.get("rule_note") else ""))
    if t == "regime change":
        return f"{c['coin']} regime: {c['old']} -> {c['new']}"
    if t == "paper fill":
        return (f"Paper book: sold YES {c['coin']} {c['market']} ({c['ladder']}) for ${c['filled_usd']:,.0f} of ${c['wanted_usd']:,.0f}"
                + (f" at {c['avg_yes_c']:.1f}c" if c.get("avg_yes_c") is not None else "") + f", edge {c.get('edge_c')}c"
                + (f" (limited by {c['limited_by']})" if c.get("limited_by") else ""))
    if t == "paper settlement":
        pnl = ", ".join(f"{k} ${v:+,.0f}" for k, v in (c.get("pnl_usd") or {}).items())
        return f"Paper book: {c['coin']} {c['key'].split('|')[-1]} settled {c['outcome']} ({pnl})"
    return json.dumps(c)


def run_paper(blocks, now, cfg, out, bt, paper_dir=None, paper_config=None):
    """Paper book step and page JSON (model/paper.py); returns the alert-worthy events. A failure never stops the monitor."""
    try:
        pcfg = paper.load_config(paper_config or paper.CONFIG)
        pdir = paper_dir or paper.PAPER_DIR
        res = paper.step(blocks, now, pcfg, cfg, pdir, get=gamma_get, post=clob_post)
        js = paper.page_json(paper.load(pdir), pcfg, now, live=res["live"], blocks=blocks, events=res["events"], backtest=bt)
        json.dump(js, open(os.path.join(out, "paper.json"), "w"), separators=(",", ":"))
        main_book = pcfg.get("alert_book")
        print(f"paper: {sum(1 for e in res['events'] if e['type'] == 'paper fill')} fills, "
              f"{sum(1 for e in res['events'] if e['type'] == 'paper settlement')} settlements, {len(js['open_positions'])} open positions")
        return [e for e in res["events"] if e["type"] == "paper settlement" or e.get("book") == main_book], None
    except Exception as e:
        traceback.print_exc()
        return [], f"paper book: {type(e).__name__}: {e}"


# ---------------------------------------------------------------- main
def _coin_job(coin, cfg, now):
    """One coin's block, safe to run in a worker process: (coin, block, regime history, seconds)."""
    tc = time.time()
    try:
        block, hist = coin_block(coin, cfg, now)
    except Exception as e:
        traceback.print_exc()
        block, hist = dict(errors=[f"{type(e).__name__}: {e}"], ladders=[], best=[], ideas=[], arbs=[], failed=True), None
    return coin, block, hist, time.time() - tc


def run_coins(coins, cfg, now):
    """Price every coin, in parallel worker processes when there is more than one CPU (each coin is independent and
    mostly CPU-bound: the run's wall-clock time is what GitHub Actions bills). MONITOR_WORKERS=1 forces one process."""
    workers = int(os.environ.get("MONITOR_WORKERS") or min(len(coins), os.cpu_count() or 1))
    if workers <= 1 or len(coins) == 1:
        return [_coin_job(c, cfg, now) for c in coins]
    from concurrent.futures import ProcessPoolExecutor
    import multiprocessing as mp
    with ProcessPoolExecutor(max_workers=workers, mp_context=mp.get_context("fork")) as ex:
        return list(ex.map(_coin_job, coins, [cfg] * len(coins), [now] * len(coins)))


def load_json(p, default):
    try:
        return json.load(open(p))
    except (OSError, ValueError):
        return default


def main(coins=None, out=None, config=None, paper_dir=None, paper_config=None):
    cfg = json.load(open(config or os.path.join(ROOT, "config", "monitor.json")))
    coins = coins or cfg["coins"]; out = out or os.path.join(ROOT, "site", "data")
    os.makedirs(out, exist_ok=True)
    now = datetime.now(timezone.utc).replace(microsecond=0)
    prev = load_json(os.path.join(out, "latest.json"), {})
    t0 = time.time(); blocks, regimes = {}, load_json(os.path.join(out, "regime.json"), {})
    for coin, block, hist, secs in run_coins(coins, cfg, now):
        blocks[coin] = block
        if hist: regimes[coin] = dict(current=block["regime"], history=hist)
        print(f"{coin}: {len(block.get('ladders', []))} ladders, {len(block.get('best', []))} best bets, "
              f"{secs:.0f}s, errors={block.get('errors')}", flush=True)
    # changes since the previous run (for alerts): new best bets and regime changes. `seen` remembers each best bet's
    # last appearance for 24 h, so a market flickering around a hurdle, or a coin whose run failed, is not re-alerted.
    changes, seen = [], dict(prev.get("seen", {}))
    stamp = now.strftime("%Y-%m-%dT%H:%M:%SZ"); cut24 = (now - timedelta(hours=24)).strftime("%Y-%m-%dT%H:%M:%SZ")
    seen = {k: v for k, v in seen.items() if v >= cut24}
    for coin, b in blocks.items():
        pb = prev.get("coins", {}).get(coin, {})
        changes += [dict(coin=coin, type="new best bet", key=x["key"], ladder=x["ladder"], market=f"{x['side']} {x['label']}",
                         url=x["url"], bid_c=x["bid_c"], fair_c=x.get("fair_c"), q_view_c=x.get("q_view_c"),
                         edge_view_c=x.get("edge_view_c"), ret_pct_day=x.get("ret_pct_day"), rule=x.get("best_rule"),
                         edge_c=x.get("best_edge_c"), market_edge_c=x.get("market_edge_c"), rule_ret_pct_day=x.get("best_ret_pct_day"), rule_note=x.get("rule_note"))
                    for x in b.get("best", []) if f"{coin}|{x['key']}" not in seen]
        seen.update({f"{coin}|{x['key']}": stamp for x in b.get("best", [])})
        r_old, r_new = (pb.get("regime") or {}).get("regime"), (b.get("regime") or {}).get("regime")
        if r_old and r_new and r_old != r_new: changes.append(dict(coin=coin, type="regime change", old=r_old, new=r_new))
    bt = backtest_json(cfg)
    paper_events, paper_err = run_paper(blocks, now, cfg, out, bt, paper_dir, paper_config)
    changes += paper_events
    for c in changes: c["text"] = alert_text(c)
    rank = lambda d: d.get("best_ret_pct_day") if d.get("best_ret_pct_day") is not None else (d.get("ret_pct_day") or 0)
    best = sorted([x for b in blocks.values() for x in b.get("best", [])], key=lambda d: -rank(d))
    latest = dict(asof=now.strftime("%Y-%m-%dT%H:%M:%SZ"), runtime_s=round(time.time() - t0), coins=blocks, best=best[:40],
                  changes=changes, seen=seen, paper_error=paper_err, config={k: v for k, v in cfg.items() if not k.startswith("_")},
                  regime_rules={g: best_rule(g, cfg) for g in REGIMES},
                  notes=["Polymarket bid/ask and Deribit quotes: reported at asof. Fair values, hurdles, regime: derived.",
                         "View vol defaults to the HAR realised-vol forecast (derived) unless set in config/monitor.json.",
                         "Read-only market data. Not advice; no orders are placed."])
    json.dump(latest, open(os.path.join(out, "latest.json"), "w"), separators=(",", ":"))
    json.dump(regimes, open(os.path.join(out, "regime.json"), "w"), separators=(",", ":"))
    json.dump(bt, open(os.path.join(out, "backtest.json"), "w"), separators=(",", ":"))
    hist = load_json(os.path.join(out, "history.json"), [])
    cut = (now - timedelta(days=cfg.get("history_days", 45))).strftime("%Y-%m-%dT%H:%M:%SZ")
    hist = [h for h in hist if h["asof"] >= cut]
    for coin, b in blocks.items():
        lads = b.get("ladders", [])
        hist.append(dict(asof=latest["asof"], coin=coin, index=b.get("index"), atm30=b.get("atm30"), view_vol=b.get("view_vol"),
                         regime=(b.get("regime") or {}).get("regime"), markets=sum(len(l["markets"]) for l in lads),
                         passes_both=sum(l.get("passes_both", 0) for l in lads), best_bets=len(b.get("best", [])), best_ret_pct_day=(b.get("best") or [{}])[0].get("best_ret_pct_day")))
    json.dump(hist, open(os.path.join(out, "history.json"), "w"), separators=(",", ":"))
    print(f"wrote {out} in {time.time() - t0:.0f}s; {len(best)} best bets; changes: {len(changes)}")
    return latest


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--coins", nargs="*"); ap.add_argument("--out"); ap.add_argument("--config")
    ap.add_argument("--paper-dir", help="paper book logs (default data/paper)"); ap.add_argument("--paper-config")
    a = ap.parse_args()
    main([c.upper() for c in a.coins] if a.coins else None, a.out, a.config, a.paper_dir, a.paper_config)

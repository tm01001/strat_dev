"""
paper.py - append-only paper trading book driven by the hourly live monitor (model/monitor.py). Research only: no
orders, no keys, no wallet. Settings: config/paper.json. Logs: data/paper/*.csv (committed by the workflow). Page:
site/paper/ reading site/data/paper.json.

Once a UTC day per coin, on the first monitor run at or after entry_hour_utc (12:00 UTC, the time the backtests observe
Polymarket), the book takes a daily step, in the backtest's order:
  1. settle: every held market that Polymarket has resolved (Gamma closed, outcome prices 0/1) is paid out
     (this also runs on every hourly run, so settlements are logged when they happen);
  2. mark: every held market of that coin at the Polymarket mid (Gamma best bid / ask);
  3. enter: each of the page's best bets for that coin is one signal. Every book sizes it from its coin sub-account
     (start_usd / number of coins, not rebalanced): stake = stake_pct x the sub-account's marked value; cut to the
     market cap (market_cap_pct of the sub-account, less what the book already holds there, marked); the day's stakes
     scaled pro rata to the cash (no leverage). The fill then follows the book's fill model:
       depth  sells YES into the Polymarket order book (CLOB /books, reported), level by level, only at prices where the
              rule still passes (bid - taker fee - smile fair >= the rule's edge), so a thin book leaves stake unspent;
       top    the whole stake at the best bid the page showed, whatever the depth (the backtests' assumption).
Selling YES at p = buying NO at 1 - p plus the taker fee rate x p (1 - p) per share (Polymarket's crypto fee schedule,
rate 1%, matches the backtests). A NO share pays $1 if the level is not touched by the window end, else $0.

Logs (one row per event, never edited; loading drops repeated keys, so duplicate or overlapping runs are harmless, and
.gitattributes merges them line by line):
  days.csv         date, coin: the daily step was taken (a missed day has no row)
  signals.csv      one row per best bet per day: the rule, its inputs, the order book at the rule's limit price
  fills.csv        one row per signal per book: stake wanted, after caps, filled, NO shares, prices
  marks.csv        date, market: the Polymarket bid / ask / mid used to value held positions
  settlements.csv  market: resolution (touched or not), NO payout, Polymarket's resolution time
Equity, P&L and statistics are rebuilt from the logs on every run (replay), never stored.

Usage (normally called by monitor.main): python3 model/paper.py --rebuild   # site/data/paper.json from the logs only
"""
import argparse, json, math, os, sys
from datetime import date, datetime, timedelta, timezone
import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
PAPER_DIR = os.path.join(ROOT, "data", "paper")
CONFIG = os.path.join(ROOT, "config", "paper.json")
GAMMA = "https://gamma-api.polymarket.com"
CLOB = "https://clob.polymarket.com"
EPS = 1e-9

# name -> (columns, key columns)
TABLES = {
    "days": (["date", "coin", "ts", "regime", "rule", "signals", "tested_signals", "status"], ["date", "coin"]),
    "signals": (["signal_id", "date", "ts", "coin", "regime", "rule", "rule_id", "tested", "rule_note", "kind", "ladder",
                 "event", "url", "market_id", "yes_token", "key", "side", "level", "label", "window_end", "days_left",
                 "bid_c", "ask_c", "fair_c", "q_view_c", "wick_c", "fee_c", "edge_c", "min_edge_c", "limit_c",
                 "book_bid_c", "book_ask_c", "depth_shares", "depth_usd", "levels", "book_source", "fee_schedule"],
                ["signal_id"]),
    "fills": (["fill_id", "signal_id", "book", "date", "ts", "coin", "market_id", "key", "account_usd", "wanted_usd",
               "capped_usd", "filled_usd", "shares", "avg_yes_c", "no_cost_c", "limited_by"], ["fill_id"]),
    "marks": (["date", "ts", "coin", "market_id", "key", "bid_c", "ask_c", "mark_c", "source"], ["date", "market_id"]),
    "settlements": (["market_id", "coin", "key", "outcome", "payout_no", "resolved_at", "detected_at", "source"],
                    ["market_id"]),
}
NUM = {"signals", "level", "days_left", "bid_c", "ask_c", "fair_c", "q_view_c", "wick_c", "fee_c", "edge_c", "min_edge_c",
       "limit_c", "book_bid_c", "book_ask_c", "depth_shares", "depth_usd", "account_usd", "wanted_usd", "capped_usd",
       "filled_usd", "shares", "avg_yes_c", "no_cost_c", "mark_c", "payout_no", "tested_signals"}
STR_ID = {"market_id", "yes_token"}


def load_config(path=CONFIG):
    return json.load(open(path))


# ---------------------------------------------------------------- logs
def load(dir_=PAPER_DIR):
    """{table: DataFrame} with every column of TABLES, repeated keys dropped (first kept)."""
    out = {}
    for name, (cols, keys) in TABLES.items():
        p = os.path.join(dir_, f"{name}.csv")
        df = pd.read_csv(p, dtype={c: str for c in STR_ID | {"date"}}, keep_default_na=False, na_values=[""]) \
            if os.path.exists(p) and os.path.getsize(p) else pd.DataFrame(columns=cols)
        for c in cols:
            if c not in df.columns: df[c] = np.nan
        df = df[cols]
        df = df[df[keys[0]].notna() & (df[keys[0]].astype(str) != keys[0])]          # a repeated header line
        for c in cols:
            if c in NUM: df[c] = pd.to_numeric(df[c], errors="coerce")
            elif c in STR_ID: df[c] = df[c].astype(str).str.replace(r"\.0$", "", regex=True)
        if "tested" in df.columns:
            df["tested"] = df["tested"].map(lambda v: str(v).strip().lower() in ("true", "1"))
        out[name] = df.drop_duplicates(keys, keep="first").reset_index(drop=True)
    return out


def append(dir_, name, rows, have=None):
    """Append rows whose key is not in the log yet; returns the rows written."""
    if not rows: return []
    cols, keys = TABLES[name]
    os.makedirs(dir_, exist_ok=True)
    p = os.path.join(dir_, f"{name}.csv")
    if have is None: have = load(dir_)[name]
    seen = set(map(tuple, have[keys].astype(str).values.tolist())) if len(have) else set()
    new = []
    for r in rows:
        k = tuple(str(r.get(c)) for c in keys)
        if k in seen: continue
        seen.add(k); new.append(r)
    if not new: return []
    df = pd.DataFrame(new)
    for c in cols:
        if c not in df.columns: df[c] = None
    head = not os.path.exists(p) or os.path.getsize(p) == 0
    df[cols].to_csv(p, mode="a", header=head, index=False, float_format="%.6g", lineterminator="\n")
    return new


# ---------------------------------------------------------------- rules and fills
def fee(p, rate):
    """Taker fee per share at YES price p (probability units): rate x p (1 - p)."""
    return rate * p * (1.0 - p)


def passes(p, sig, rate):
    """Does selling YES at price p (probability units) still meet the signal's rule?
    market_edge: p - fee - smile fair >= min edge. two_hurdles: p >= smile fair and p - fee - view fair - wick >= min edge."""
    net = (p - fee(p, rate)) * 100.0
    m = float(sig["min_edge_c"])
    if sig.get("rule_kind") == "two_hurdles":
        return p * 100.0 >= float(sig["fair_c"]) - EPS and net - float(sig["q_view_c"]) - float(sig.get("wick_c") or 0) >= m - EPS
    return net - float(sig["fair_c"]) >= m - EPS


def limit_price(sig, rate, tick=0.001):
    """Lowest YES price, on Polymarket's 0.1c grid, at which the rule still passes (p - fee(p) rises with p)."""
    lo, hi = 0.0, 1.0
    if not passes(hi - tick, sig, rate): return None
    for _ in range(40):
        mid = 0.5 * (lo + hi)
        if passes(mid, sig, rate): hi = mid
        else: lo = mid
    return math.ceil(hi / tick - 1e-6) * tick


def walk_book(bids, limit, usd, rate, min_shares=5.0):
    """Sell YES into bids [(price, YES shares)] best first, only at prices >= limit, until usd of NO cost is spent.
    Returns (filled_usd, NO shares, average YES price). Under min_shares (Polymarket's minimum order) fills nothing."""
    spent = shares = notional = 0.0
    for p, size in sorted(bids, key=lambda x: -x[0]):
        if limit is None or p < limit - EPS or spent >= usd - EPS: break
        c = 1.0 - p + fee(p, rate)
        n = min(size, (usd - spent) / c)
        if n <= 0: continue
        spent += n * c; shares += n; notional += n * p
    if shares < min_shares: return 0.0, 0.0, None
    return spent, shares, notional / shares


def depth_at(bids, limit, rate):
    """YES shares and NO cost ($) available at prices >= limit, and those levels as 'price:size|...'."""
    lv = [(p, s) for p, s in sorted(bids, key=lambda x: -x[0]) if limit is not None and p >= limit - EPS]
    return (sum(s for _, s in lv), sum(s * (1 - p + fee(p, rate)) for p, s in lv),
            "|".join(f"{p:g}:{s:g}" for p, s in lv[:20]))


# ---------------------------------------------------------------- replay
def _events(log):
    """Fills (with shares) and settlements, in time order: (ts, kind, row), kind 0 = fill, 1 = settlement. A settlement
    is placed at Polymarket's resolution time (else when it was seen)."""
    ev = [(r.ts, 0, r) for r in log["fills"].itertuples(index=False) if r.shares > 0]
    for r in log["settlements"].itertuples(index=False):
        ev.append((r.resolved_at if isinstance(r.resolved_at, str) and r.resolved_at else r.detected_at, 1, r))
    ev.sort(key=lambda e: (e[0], e[1]))
    return ev


def _apply(books, kind, r):
    if kind == 0:
        b = books.setdefault(r.book, dict(cash={}, pos={}, realised={}, closed=[]))
        b["cash"][r.coin] = b["cash"].get(r.coin, 0.0) - r.filled_usd
        p = b["pos"].setdefault((r.coin, r.market_id), dict(shares=0.0, cost=0.0, n=0, key=r.key, first=r.date, last=r.date))
        p["shares"] += r.shares; p["cost"] += r.filled_usd; p["n"] += 1; p["last"] = r.date
        return
    for b in books.values():
        p = b["pos"].pop((r.coin, r.market_id), None)
        if p is None: continue
        pay = p["shares"] * float(r.payout_no)
        b["cash"][r.coin] = b["cash"].get(r.coin, 0.0) + pay
        b["realised"][r.coin] = b["realised"].get(r.coin, 0.0) + pay - p["cost"]
        b["closed"].append(dict(coin=r.coin, market_id=r.market_id, key=r.key, outcome=r.outcome, payout_no=float(r.payout_no),
                                resolved_at=r.resolved_at, shares=p["shares"], cost_usd=p["cost"], payout_usd=pay,
                                pnl_usd=pay - p["cost"], entries=p["n"], first=p["first"], last=p["last"]))


def replay(log, until=None):
    """Positions and cash per book after every fill and settlement up to `until` (a UTC date, inclusive), rebuilt from
    the logs. Returns {book: dict(cash={coin: usd spent (-) or received (+)}, pos={(coin, market_id): dict(shares, cost,
    n, key, first, last)}, realised={coin: usd}, closed=[...])}; start cash is not included (callers add it)."""
    books = {}
    for t, kind, r in _events(log):
        if until is not None and date.fromisoformat(t[:10]) > until: break
        _apply(books, kind, r)
    return books


def last_marks(log, until=None):
    """{market_id: YES mark (probability)} from the latest mark row on or before `until`."""
    m = log["marks"]
    if until is not None and len(m): m = m[m.date.map(date.fromisoformat) <= until]
    if not len(m): return {}
    m = m.sort_values(["date", "ts"])
    return {k: v / 100.0 for k, v in zip(m.market_id, m.mark_c) if pd.notna(v)}


def fill_marks(log):
    """Fallback marks: each market's latest fill price (for a market not yet marked)."""
    f = log["fills"]
    f = f[f.shares > 0].sort_values("ts")
    return {k: v / 100.0 for k, v in zip(f.market_id, f.avg_yes_c) if pd.notna(v)}


def coin_value(book_state, coin, start_cash, marks):
    """Sub-account value: cash + open NO positions at the mark, plus the marked value of each market."""
    cash = start_cash + (book_state or {}).get("cash", {}).get(coin, 0.0) if book_state else start_cash
    held = {m: p for (c, m), p in (book_state or {}).get("pos", {}).items() if c == coin}
    mv = {m: p["shares"] * (1.0 - marks.get(m, 0.0)) for m, p in held.items()}
    return cash, cash + sum(mv.values()), mv


# ---------------------------------------------------------------- Polymarket reads
def gamma_markets(ids, get):
    """{market id: Gamma market}, open and closed (Gamma /markets omits closed markets unless closed=true)."""
    ids = sorted({str(i) for i in ids if i and str(i) != "nan"}); out = {}
    for i in range(0, len(ids), 40):
        chunk = [("id", x) for x in ids[i:i + 40]]
        for extra in ([], [("closed", "true")]):
            for m in get(f"{GAMMA}/markets", chunk + extra + [("limit", "100")]) or []:
                out[str(m.get("id"))] = m
    return out


def clob_bids(tokens, post):
    """{YES token: [(price, size)] bids} from CLOB POST /books (reported); {} if the call fails."""
    tokens = [t for t in dict.fromkeys(tokens) if t and t != "nan"]; out = {}
    for i in range(0, len(tokens), 50):
        res = post(f"{CLOB}/books", [{"token_id": t} for t in tokens[i:i + 50]]) or []
        for b in res:
            out[str(b.get("asset_id"))] = dict(
                bids=[(float(x["price"]), float(x["size"])) for x in b.get("bids") or []],
                asks=[(float(x["price"]), float(x["size"])) for x in b.get("asks") or []])
    return out


def resolution(m):
    """(outcome, NO payout) once Polymarket has resolved the market, else None."""
    if not m.get("closed"): return None
    try:
        outs = json.loads(m.get("outcomes") or "[]"); px = [float(x) for x in json.loads(m.get("outcomePrices") or "[]")]
    except (TypeError, ValueError):
        return None
    if len(outs) != 2 or len(px) != 2 or "No" not in outs: return None
    no = px[outs.index("No")]
    if no not in (0.0, 0.5, 1.0) or abs(sum(px) - 1.0) > 1e-6: return None             # prices not final yet
    return ("not touched" if no == 1.0 else "touched" if no == 0.0 else "split"), no


def mid_of(m):
    bid, ask = m.get("bestBid"), m.get("bestAsk")
    try:
        bid = None if bid is None else float(bid); ask = None if ask is None else float(ask)
    except (TypeError, ValueError):
        bid = ask = None
    if bid is not None and ask is not None and 0 <= bid <= ask <= 1: return bid, ask, 0.5 * (bid + ask), "Gamma mid"
    ltp = m.get("lastTradePrice")
    return bid, ask, (float(ltp) if ltp not in (None, "") else None), "Gamma last trade"


# ---------------------------------------------------------------- the step
def stamp(t):
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def signal_rows(coin, block, now, cfg_mon):
    """The coin's best bets as signal dicts (book-independent)."""
    rule = block.get("best_rule") or {}; reg = (block.get("regime") or {}).get("regime")
    rule_id = rule.get("backtest") or ("two hurdles" if rule.get("rule") == "two_hurdles" else rule.get("rule"))
    out = []
    for x in block.get("best", []):
        tested = bool(rule.get("backtest")) and not x.get("rule_note")
        out.append(dict(signal_id=f"{now.date().isoformat()}|{coin}|{x['key']}", date=now.date().isoformat(), ts=stamp(now),
                        coin=coin, regime=reg, rule=x.get("best_rule"), rule_id=rule_id, rule_kind=rule.get("rule"),
                        tested=tested, rule_note=x.get("rule_note"), kind=x.get("kind"), ladder=x.get("ladder"),
                        event=x.get("event"), url=x.get("url"), market_id=str(x.get("market_id") or ""),
                        yes_token=str(x.get("yes_token") or ""), key=x["key"], side=x.get("side"), level=x.get("level"),
                        label=x.get("label"), window_end=x.get("window_end"), days_left=x.get("days_left"),
                        bid_c=x.get("bid_c"), ask_c=x.get("ask_c"), fair_c=x.get("fair_c"), q_view_c=x.get("q_view_c"),
                        wick_c=x.get("wick_c"), fee_c=x.get("fee_c"), edge_c=x.get("best_edge_c"),
                        min_edge_c=rule.get("min_edge_c", cfg_mon.get("min_edge_c")),
                        fee_schedule=x.get("fee_schedule")))
    return out


def in_book(sig, book):
    return book.get("scope", "tested") == "all" or bool(sig["tested"])


def size_and_fill(sigs, book, state, start_cash, marks, books_by_token, rate, coin):
    """One book's fills for one coin's signals on one day: stake, market cap, cash scaling, then the fill model."""
    cash, value, mv = coin_value(state, coin, start_cash, marks)
    pct = float(book["stake_pct"]) / 100.0; cap = book.get("market_cap_pct")
    bets = []
    for s in sigs:
        if not in_book(s, book): continue
        want = pct * value
        amt, why = want, []
        if not s.get("market_id"): amt, why = 0.0, ["no market id"]
        if cap is not None:
            room = max(0.0, float(cap) / 100.0 * value - mv.get(s["market_id"], 0.0))
            if room < amt - 1e-9: amt, why = room, why + ["market cap"]
        bets.append([s, want, amt, why])
    tot = sum(b[2] for b in bets)
    if tot > cash + 1e-9 and tot > 0:
        k = max(cash, 0.0) / tot
        for b in bets: b[2] *= k; b[3].append("cash")
    rows = []
    for s, want, amt, why in bets:
        filled = shares = 0.0; avg = None
        if amt > 0.005:
            if book.get("fill", "depth") == "top":
                p = float(s["bid_c"]) / 100.0
                c = 1.0 - p + fee(p, rate); filled, shares, avg = amt, amt / c, p
            else:
                bk = books_by_token.get(s["yes_token"])
                if bk is None: why = why + ["no order book"]
                else:
                    filled, shares, avg = walk_book(bk["bids"], s["limit"], amt, rate)
                    if filled < amt - 0.005: why = why + ["depth"]
        rows.append(dict(fill_id=f"{s['signal_id']}|{book['id']}", signal_id=s["signal_id"], book=book["id"], date=s["date"],
                         ts=s["ts"], coin=coin, market_id=s["market_id"], key=s["key"], account_usd=round(value, 2),
                         wanted_usd=round(want, 2), capped_usd=round(amt, 2), filled_usd=round(filled, 4),
                         shares=round(shares, 4), avg_yes_c=None if avg is None else round(avg * 100, 4),
                         no_cost_c=None if not shares else round(filled / shares * 100, 4), limited_by=", ".join(why)))
    return rows


def step(blocks, now, cfg, cfg_mon, dir_=PAPER_DIR, get=None, post=None):
    """One monitor run: settle resolved markets; once a day per coin (first run at or after entry_hour_utc): mark,
    log signals and fill every book. Returns dict(events=[...], live=dict(market_id: Gamma market)) for the page."""
    rate = float(cfg_mon.get("taker_fee_rate", 0.01)); coins = cfg.get("coins") or list(blocks)
    start_cash = float(cfg["start_usd"]) / len(coins)
    log = load(dir_)
    state = replay(log)
    held = {m for b in state.values() for (_, m), p in b["pos"].items() if p["shares"] > 0}
    events, live = [], {}
    today = now.date().isoformat()
    due = [c for c in coins if c in blocks and not blocks[c].get("failed") and now.hour >= int(cfg.get("entry_hour_utc", 12))
           and not ((log["days"].date == today) & (log["days"].coin == c)).any()]
    sigs_by_coin = {c: signal_rows(c, blocks[c], now, cfg_mon) for c in due}
    want_ids = held | {s["market_id"] for c in due for s in sigs_by_coin[c]}
    if want_ids and get is not None:
        live = gamma_markets(want_ids, get)

    # 1. settle (every run)
    st_rows = []
    for (coin, mid) in sorted({(c, m) for b in state.values() for (c, m), p in b["pos"].items()}):
        g = live.get(mid)
        res = resolution(g) if g else None
        if res is None: continue
        key = next(p["key"] for b in state.values() for (c, m), p in b["pos"].items() if m == mid)
        st_rows.append(dict(market_id=mid, coin=coin, key=key, outcome=res[0], payout_no=res[1],
                            resolved_at=(str(g.get("closedTime") or "")[:19].replace(" ", "T") + "Z") if g.get("closedTime") else stamp(now),
                            detected_at=stamp(now), source="Polymarket Gamma: closed, outcomePrices"))
    st_rows = append(dir_, "settlements", st_rows, log["settlements"])
    if st_rows:
        log = load(dir_); after = replay(log)
        for r in st_rows:
            pnl = {bid: next((x["pnl_usd"] for x in b["closed"] if x["market_id"] == r["market_id"]), None)
                   for bid, b in after.items()}
            events.append(dict(type="paper settlement", coin=r["coin"], key=r["key"], market_id=r["market_id"],
                               outcome=r["outcome"], payout_no=r["payout_no"], pnl_usd={k: round(v, 2) for k, v in pnl.items() if v is not None}))
        state = after

    # 2-3. daily step per coin: marks, signals, fills
    if due:
        marks = {**fill_marks(log), **last_marks(log)}
        mark_rows = []
        def mark_row(coin, mid, key):
            g = live.get(mid)
            if not g or resolution(g): return
            bid, ask, mk, src = mid_of(g)
            if mk is None: return
            marks[mid] = mk
            mark_rows.append(dict(date=today, ts=stamp(now), coin=coin, market_id=mid, key=key, bid_c=None if bid is None else round(bid * 100, 3),
                                  ask_c=None if ask is None else round(ask * 100, 3), mark_c=round(mk * 100, 3), source=src))
        for coin in due:
            for b in state.values():
                for (c, m), p in b["pos"].items():
                    if c == coin and m not in {r["market_id"] for r in mark_rows}: mark_row(coin, m, p["key"])
        tokens = [s["yes_token"] for c in due for s in sigs_by_coin[c] if s["yes_token"]]
        try:
            books_by_token = clob_bids(tokens, post) if (tokens and post is not None) else {}
            book_src = "Polymarket CLOB /books" if books_by_token else "none"
        except Exception as e:                                                       # fills fall back, logged
            books_by_token, book_src = {}, f"CLOB /books failed: {type(e).__name__}"
        sig_rows, fill_rows, day_rows = [], [], []
        for coin in due:
            sigs = sigs_by_coin[coin]
            for s in sigs:
                s["limit"] = limit_price(s, rate)
                bk = books_by_token.get(s["yes_token"])
                s["limit_c"] = None if s["limit"] is None else round(s["limit"] * 100, 2)
                if bk:
                    s["book_bid_c"] = round(max((p for p, _ in bk["bids"]), default=float("nan")) * 100, 2) if bk["bids"] else None
                    s["book_ask_c"] = round(min((p for p, _ in bk["asks"]), default=float("nan")) * 100, 2) if bk["asks"] else None
                    sh, usd, lv = depth_at(bk["bids"], s["limit"], rate)
                    s.update(depth_shares=round(sh, 2), depth_usd=round(usd, 2), levels=lv, book_source=book_src)
                else:
                    s["book_source"] = book_src if not books_by_token else "token not in CLOB reply"
            for book in cfg["books"]:
                fill_rows += size_and_fill(sigs, book, state.get(book["id"]), start_cash, marks, books_by_token, rate, coin)
            sig_rows += sigs
            reg = (blocks[coin].get("regime") or {}).get("regime"); rule = (blocks[coin].get("best_rule") or {}).get("label")
            day_rows.append(dict(date=today, coin=coin, ts=stamp(now), regime=reg, rule=rule, signals=len(sigs),
                                 tested_signals=sum(1 for s in sigs if s["tested"]),
                                 status="ok" if not blocks[coin].get("errors") else "ok with errors: " + "; ".join(blocks[coin]["errors"])[:300]))
        # marks for markets entered today, at the same mid
        for f in fill_rows:
            if f["shares"] > 0 and f["market_id"] not in {r["market_id"] for r in mark_rows}: mark_row(f["coin"], f["market_id"], f["key"])
        append(dir_, "signals", sig_rows, log["signals"])
        new_fills = append(dir_, "fills", fill_rows, log["fills"])
        append(dir_, "marks", mark_rows, log["marks"])
        append(dir_, "days", day_rows, log["days"])
        by_sig = {s["signal_id"]: s for s in sig_rows}
        for f in new_fills:                                                        # alerts: fills that bought something
            if not f["shares"]: continue
            s = by_sig[f["signal_id"]]
            events.append(dict(type="paper fill", book=f["book"], coin=f["coin"], key=f["key"], market_id=f["market_id"],
                               ladder=s["ladder"], market=f"{s['side']} {s['label']}", url=s["url"], rule=s["rule"],
                               tested=s["tested"], bid_c=s["bid_c"], fair_c=s["fair_c"], edge_c=s["edge_c"],
                               wanted_usd=f["wanted_usd"], filled_usd=round(f["filled_usd"], 2), shares=round(f["shares"], 2),
                               avg_yes_c=f["avg_yes_c"], limited_by=f["limited_by"]))
    return dict(events=events, live=live)


# ---------------------------------------------------------------- statistics and page JSON
def curve(log, cfg, today, live_marks=None):
    """Daily marked value per book and coin, from the first daily step to `today` (UTC), rebuilt from the logs:
    fills and settlements by date, marks carried forward (a market not marked yet uses its fill price). With
    live_marks, the last day is valued at those (the 'now' point). Returns DataFrame book, coin, date, cash, open_value,
    open_cost, value."""
    coins = cfg.get("coins"); start_cash = float(cfg["start_usd"]) / len(coins)
    cols = ["book", "coin", "date", "cash", "open_value", "open_cost", "value"]
    if not len(log["days"]): return pd.DataFrame(columns=cols)
    d0 = min(date.fromisoformat(x) for x in log["days"].date)
    days = [d0 + timedelta(days=i) for i in range((today - d0).days + 1)]
    cur = fill_marks(log); mk = log["marks"]
    by_day = {d: g for d, g in mk.groupby("date")} if len(mk) else {}
    ev = _events(log); i = 0; books = {}; rows = []
    for d in days:
        ds = d.isoformat()
        while i < len(ev) and ev[i][0][:10] <= ds:
            _apply(books, ev[i][1], ev[i][2]); i += 1
        if ds in by_day:
            g = by_day[ds].sort_values("ts")
            cur.update({k: v / 100.0 for k, v in zip(g.market_id, g.mark_c) if pd.notna(v)})
        marks = {**cur, **live_marks} if (d == today and live_marks) else cur
        for book in cfg["books"]:
            b = books.get(book["id"])
            for coin in coins:
                cash, value, mv = coin_value(b, coin, start_cash, marks)
                cost = sum(p["cost"] for (c, _), p in (b or {}).get("pos", {}).items() if c == coin)
                rows.append(dict(book=book["id"], coin=coin, date=ds, cash=cash, open_value=value - cash, open_cost=cost, value=value))
    return pd.DataFrame(rows, columns=cols)


def stats(v, start, min_days=30):
    """Return, annualised return / vol / Sharpe (daily marked values, 365-day year, risk-free 0, as the backtests) and
    drawdowns. Annualised figures are None before min_days of history."""
    v = np.asarray(v, float); n = len(v)
    out = dict(value=v[-1] if n else start, pnl=(v[-1] - start) if n else 0.0, return_pct=(v[-1] / start - 1) * 100 if n else 0.0,
               days=n, ann_return_pct=None, ann_vol_pct=None, sharpe=None, max_drawdown_pct=None, drawdown_pct=None)
    if n == 0: return out
    path = np.r_[start, v]; peak = np.maximum.accumulate(path); dd = path / peak - 1
    out["max_drawdown_pct"] = dd.min() * 100; out["drawdown_pct"] = dd[-1] * 100
    if n >= min_days:
        dr = np.diff(path) / path[:-1]; vol = dr.std(ddof=1) * math.sqrt(365)
        out["ann_return_pct"] = ((path[-1] / start) ** (365.0 / n) - 1) * 100
        out["ann_vol_pct"] = vol * 100
        out["sharpe"] = dr.mean() * 365 / vol if vol > 0 else None
    return out


def _r(x, n=2):
    if x is None: return None
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return None if not math.isfinite(x) else round(x, n)


def next_step(log, cfg, now):
    h = int(cfg.get("entry_hour_utc", 12)); today = now.date().isoformat()
    if now.hour < h: return f"today at the first run after {h:02d}:00 UTC"
    done = set(log["days"].coin[log["days"].date == today]) if len(log["days"]) else set()
    left = [c for c in cfg["coins"] if c not in done]
    return f"at the next run (today's is still due for {', '.join(left)})" if left else f"tomorrow at the first run after {h:02d}:00 UTC"


def page_json(log, cfg, now, live=None, blocks=None, events=None, backtest=None):
    """Everything site/paper/ shows: books (stats, equity by day, by coin, by rule), open and closed positions, recent
    fills and signals, the backtest each book is compared with."""
    coins = cfg["coins"]; start = float(cfg["start_usd"]); start_cash = start / len(coins); today = now.date()
    live = live or {}
    live_marks = {}
    for mid, g in live.items():
        if resolution(g): continue
        _, _, mk, _ = mid_of(g)
        if mk is not None: live_marks[mid] = mk
    cv = curve(log, cfg, today, live_marks)
    sig = log["signals"].set_index("signal_id") if len(log["signals"]) else pd.DataFrame()
    st = replay(log); marks = {**fill_marks(log), **last_marks(log), **live_marks}
    # what the page knows about each held market right now (perp touch flags, distance), from the monitor's ladders
    now_info = {}
    for coin, b in (blocks or {}).items():
        for lad in b.get("ladders", []):
            for m in lad.get("markets", []):
                now_info[(coin, m["key"])] = dict(distance_pct=m.get("distance_pct"), status=m.get("status"),
                                                  touched=m.get("touched"), fair_c=m.get("fair_c"), bid_c=m.get("bid_c"),
                                                  ask_c=m.get("ask_c"))
    fills = log["fills"]; sigs = log["signals"]; sett = log["settlements"]
    out_books = []
    for book in cfg["books"]:
        bid = book["id"]; b = st.get(bid, dict(cash={}, pos={}, realised={}, closed=[]))
        g = cv[cv.book == bid]
        tot = g.groupby("date", sort=True)[["cash", "open_value", "open_cost", "value"]].sum().reset_index()
        # daily points exclude today (valued live); the 'now' value includes live marks
        hist = tot[tot.date < today.isoformat()]
        nowv = tot[tot.date == today.isoformat()]
        vals = list(hist.value) + (list(nowv.value) if len(nowv) else [])
        s_all = stats(vals, start)
        f = fills[fills.book == bid]
        ff = f[f.shares > 0]
        realised = sum(b["realised"].values())
        open_val = sum(p["shares"] * (1 - marks.get(m, 0.0)) for (c, m), p in b["pos"].items())
        open_cost = sum(p["cost"] for p in b["pos"].values())
        won = sum(1 for x in b["closed"] if x["outcome"] == "not touched"); lost = sum(1 for x in b["closed"] if x["outcome"] == "touched")
        # P&L per $1 payout on settled fills (comparable with the backtests' "c per $1": each fill is one market-day)
        pay = dict(zip(sett.market_id, sett.payout_no))
        sf = ff[ff.market_id.isin(pay)]
        per = [(pay[m] * 100 - c) for m, c in zip(sf.market_id, sf.no_cost_c)]
        by_coin = {}
        for coin in coins:
            gc = g[g.coin == coin].sort_values("date")
            hc = gc[gc.date < today.isoformat()]; vc = list(hc.value) + list(gc[gc.date == today.isoformat()].value)
            sc = stats(vc, start_cash)
            fc = ff[ff.coin == coin]
            by_coin[coin] = dict(value=_r(sc["value"]), pnl=_r(sc["pnl"]), return_pct=_r(sc["return_pct"]),
                                 max_drawdown_pct=_r(sc["max_drawdown_pct"]), sharpe=_r(sc["sharpe"]),
                                 cash=_r(start_cash + b["cash"].get(coin, 0.0)), realised=_r(b["realised"].get(coin, 0.0)),
                                 open_positions=sum(1 for (c, _), p in b["pos"].items() if c == coin), fills=len(fc),
                                 staked=_r(fc.filled_usd.sum()))
        by_rule = {}
        if len(ff) and len(sigs):
            fr = ff.merge(sigs[["signal_id", "rule_id", "tested"]], on="signal_id", how="left")
            for rid, gr in fr.groupby(fr.rule_id.fillna("?")):
                srr = gr[gr.market_id.isin(pay)]
                pp = [(pay[m] * 100 - c) for m, c in zip(srr.market_id, srr.no_cost_c)]
                by_rule[rid] = dict(fills=len(gr), settled=len(srr), staked=_r(gr.filled_usd.sum()),
                                    pnl_per_payout_c=_r(np.mean(pp)) if pp else None)
        wanted = f.wanted_usd.sum(); filled = f.filled_usd.sum(); capped = f.capped_usd.sum()
        out_books.append(dict(
            id=bid, name=book["name"], short=book.get("short", bid), headline=bool(book.get("headline")), stake_pct=book["stake_pct"],
            market_cap_pct=book.get("market_cap_pct"), fill=book.get("fill", "depth"), scope=book.get("scope", "tested"),
            note=book.get("note"), backtest=book.get("backtest"),
            stats=dict(value=_r(s_all["value"]), pnl=_r(s_all["pnl"]), return_pct=_r(s_all["return_pct"]),
                       ann_return_pct=_r(s_all["ann_return_pct"]), ann_vol_pct=_r(s_all["ann_vol_pct"]),
                       sharpe=_r(s_all["sharpe"]), max_drawdown_pct=_r(s_all["max_drawdown_pct"]),
                       drawdown_pct=_r(s_all["drawdown_pct"]), days=s_all["days"], realised=_r(realised),
                       unrealised=_r(open_val - open_cost), open_value=_r(open_val), open_cost=_r(open_cost),
                       cash=_r(start + sum(b["cash"].values())),
                       deployed_pct=_r(open_val / s_all["value"] * 100 if s_all["value"] else None, 1),
                       open_positions=len(b["pos"]), fills=len(ff), signals=len(f), markets=int(ff.market_id.nunique()),
                       settled=len(b["closed"]), won=won, lost=lost,
                       hit_pct=_r(won / (won + lost) * 100, 1) if won + lost else None,
                       pnl_per_payout_c=_r(np.mean(per)) if per else None, settled_fills=len(per),
                       wanted_usd=_r(wanted), capped_usd=_r(capped), filled_usd=_r(filled),
                       fill_rate_pct=_r(filled / capped * 100, 1) if capped > 0 else None),
            equity=dict(date=list(tot.date), value=[_r(x) for x in tot.value], cash=[_r(x) for x in tot.cash],
                        open_value=[_r(x) for x in tot.open_value]),
            equity_by_coin={coin: [_r(x) for x in g[g.coin == coin].sort_values("date").value] for coin in coins},
            by_coin=by_coin, by_rule=by_rule))
    # positions (all books), joined with their first signal for labels
    def label_of(key, coin, mid):
        if len(sig) == 0: return {}
        s = sigs[(sigs.market_id == mid)]
        if not len(s): return {}
        s = s.iloc[-1]
        return dict(ladder=s.ladder, kind=s.kind, side=s.side, level=_r(s.level, 6), label=s.label, url=s.url,
                    window_end=s.window_end, rule=s.rule, tested=bool(s.tested))
    open_pos, closed_pos = [], []
    for book in cfg["books"]:
        b = st.get(book["id"])
        if not b: continue
        for (coin, mid), p in b["pos"].items():
            mk = marks.get(mid); info = now_info.get((coin, p["key"]), {}); lab = label_of(p["key"], coin, mid)
            we = lab.get("window_end")
            dl = (datetime.fromisoformat(we.replace("Z", "+00:00")) - now).total_seconds() / 86400 if isinstance(we, str) and we else None
            val = p["shares"] * (1 - (mk or 0.0))
            open_pos.append(dict(book=book["id"], coin=coin, market_id=mid, key=p["key"], **lab, shares=_r(p["shares"]),
                                 cost_usd=_r(p["cost"]), avg_no_c=_r(p["cost"] / p["shares"] * 100 if p["shares"] else None),
                                 mark_yes_c=_r(None if mk is None else mk * 100), value_usd=_r(val),
                                 unrealised_usd=_r(val - p["cost"]), max_payout_usd=_r(p["shares"]),
                                 entries=p["n"], first=p["first"], last=p["last"], days_left=_r(dl, 1),
                                 distance_pct=info.get("distance_pct"), now_status=info.get("status"),
                                 touched_on_perp=bool(info.get("touched"))))
        for x in b["closed"]:
            lab = label_of(x["key"], x["coin"], x["market_id"])
            closed_pos.append(dict(book=book["id"], **{k: (_r(v) if isinstance(v, float) else v) for k, v in x.items()}, **lab,
                                   pnl_per_dollar_c=_r(x["pnl_usd"] / x["cost_usd"] * 100 if x["cost_usd"] else None)))
    open_pos.sort(key=lambda r: (r["book"], -(r["cost_usd"] or 0)))
    closed_pos.sort(key=lambda r: str(r.get("resolved_at")), reverse=True)
    recent_f = fills.sort_values(["ts", "book"], ascending=[False, True]).head(300)
    if len(recent_f) and len(sigs):
        recent_f = recent_f.merge(sigs[["signal_id", "ladder", "side", "label", "url", "rule", "tested", "bid_c", "fair_c",
                                        "edge_c", "limit_c", "book_bid_c", "depth_usd"]], on="signal_id", how="left")
    recent_s = sigs.sort_values("ts", ascending=False).head(200)
    days = log["days"].sort_values(["date", "coin"])
    first = days.date.min() if len(days) else None
    calendar_days = (today - date.fromisoformat(first)).days + 1 if first else 0
    # a day is missed when no run took the daily step for that coin (today is pending, not missed)
    missed = {c: (calendar_days - 1) - int(((days.coin == c) & (days.date < today.isoformat())).sum()) for c in coins} if first else {}
    clean = lambda df: json.loads(df.to_json(orient="records", double_precision=4)) if len(df) else []
    return dict(asof=stamp(now), start_usd=start, coins=coins, first_day=first, calendar_days=calendar_days,
                missed_days=missed, entry_hour_utc=cfg.get("entry_hour_utc", 12),
                next_step=next_step(log, cfg, now),
                books=out_books, open_positions=open_pos, closed_positions=closed_pos[:500], fills=clean(recent_f),
                signals=clean(recent_s), days=clean(days.tail(120)), events=events or [],
                backtest_rules=(backtest or {}).get("strategies"),
                notes=["Paper trades only: no orders are placed. Polymarket prices and order books are reported; fair values, "
                       "edges and every P&L figure are derived.",
                       "Fills: 'depth' books sell YES into the real order book only at prices where the rule still passes; "
                       "'top' books fill the whole stake at the best bid, as the backtests assumed.",
                       "Positions are marked at the Polymarket mid; settlement follows Polymarket's resolution."])


# ---------------------------------------------------------------- CLI
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rebuild", action="store_true", help="write site/data/paper.json from the logs (no network)")
    ap.add_argument("--out", default=os.path.join(ROOT, "site", "data"))
    a = ap.parse_args()
    cfg = load_config(); now = datetime.now(timezone.utc).replace(microsecond=0)
    bt = None
    try:
        bt = json.load(open(os.path.join(a.out, "backtest.json")))
    except (OSError, ValueError):
        pass
    js = page_json(load(), cfg, now, backtest=bt)
    os.makedirs(a.out, exist_ok=True)
    json.dump(js, open(os.path.join(a.out, "paper.json"), "w"), separators=(",", ":"))
    print(f"wrote {a.out}/paper.json: {len(js['open_positions'])} open positions, {len(js['fills'])} fills")


if __name__ == "__main__":
    main()

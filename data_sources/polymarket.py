"""Polymarket public read-only APIs: Gamma (events/markets metadata) and CLOB prices-history. No auth, no orders.

Discovery of "What price will Bitcoin/Ethereum/Solana hit ..." ladders: candidate slugs per month/year, plus Gamma's
public search; every hit is re-read by slug so all markets come with clobTokenIds, outcomes and resolution.
Price history: the CLOB /prices-history endpoint now answers 410 "retired"; its replacement is data-api
/v2/prices-history?tokenId=<YES token>&start=<epoch s>&end=<epoch s>&bucketSeconds=3600 (span <= 15 days, so long
windows are chunked), or &interval=max for 12-hour buckets. The method that worked is recorded per market.
"""
import json, re
from datetime import date, datetime, timedelta, timezone
import requests
from .http import Client, cache_path, load_cached, save_cached, key_of

GAMMA, CLOB = "https://gamma-api.polymarket.com", "https://clob.polymarket.com"
# CLOB /prices-history was retired (HTTP 410, Dec 2026); its replacement is data-api /v2/prices-history
PRICES_URLS = ["https://data-api.polymarket.com/v2/prices-history", "https://clob.polymarket.com/prices-history"]
NAMES = {"BTC": "bitcoin", "ETH": "ethereum", "SOL": "solana"}
MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"]
TITLE = re.compile(r"what price will (bitcoin|ethereum|solana|btc|eth|sol) (?:hit|reach)", re.I)
_g = Client("gamma", min_interval=0.15)
_c = Client("clob", min_interval=0.12)


def event_by_slug(slug):
    p = cache_path("polymarket", "events", f"{slug}.json")
    got = load_cached(p)
    if got is not None: return got or None
    try:
        res = _g.get(f"{GAMMA}/events", params=dict(slug=slug))
    except requests.HTTPError:
        res = []
    ev = res[0] if isinstance(res, list) and res else None
    # cache misses too, but only for windows that are over (a future slug may appear later)
    if ev is not None and ev.get("closed"): save_cached(p, ev)
    elif ev is None: save_cached(p, {})
    return ev


def candidate_slugs(coin, start, end):
    n = NAMES[coin]; out = []
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month):
        mon = MONTHS[m - 1]
        out += [(f"what-price-will-{n}-hit-in-{mon}-{y}", "monthly"), (f"what-price-will-{n}-hit-in-{mon}", "monthly"),
                (f"what-price-will-{n}-hit-in-{mon}-{y}-1", "monthly")]
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    for yy in range(start.year, end.year + 1):
        out += [(f"what-price-will-{n}-hit-in-{yy}", "yearly"), (f"what-price-will-{n}-hit-before-{yy + 1}", "yearly"),
                (f"what-price-will-{n}-hit-in-{yy}-1", "yearly")]
    return out


def search(query, pages=5):
    """Gamma public search (best effort). Returns event slugs."""
    slugs = []
    for page in range(1, pages + 1):
        p = cache_path("polymarket", "search", f"{key_of(query, page)}.json")
        res = load_cached(p)
        if res is None:
            try:
                res = _g.get(f"{GAMMA}/public-search", params=dict(q=query, page=page, limit_per_type=50, events_status="all",
                                                                   keep_closed_markets=1))
            except (requests.HTTPError, RuntimeError):
                res = {}
            save_cached(p, res)
        evs = res.get("events") or []
        slugs += [e.get("slug") for e in evs if e.get("slug")]
        if not evs or not (res.get("pagination") or {}).get("hasMore"): break
    return slugs


MON = "|".join(MONTHS)
RX_MONTHLY = re.compile(rf"^what price will (bitcoin|ethereum|solana) hit in ({MON})(?: (20\d\d))?\??$")
RX_YEARLY = re.compile(r"^what price will (bitcoin|ethereum|solana) hit (?:in|before) (20\d\d)\??$")
RX_BYDATE = re.compile(rf"^what price will (bitcoin|ethereum|solana) hit by ({MON}) (\d{{1,2}})(?:, (20\d\d))?\??$")


def classify(ev):
    """'monthly', 'yearly', 'by-date' (e.g. 'by March 31', a multi-month ladder) or None (weekly/daily/other)."""
    t = (ev.get("title") or "").lower().strip()
    if RX_MONTHLY.match(t): return "monthly"
    if RX_YEARLY.match(t): return "yearly"
    if RX_BYDATE.match(t): return "by-date"
    return None


def discover(coin, start, end):
    """All monthly / yearly / by-date 'What price will <coin> hit' events touching [start, end]. Returns (events, log)."""
    seen, out, log = set(), [], dict(slug_hits=0, search_hits=0, search_results=0)
    def add(ev, how):
        if ev and ev.get("slug") not in seen and classify(ev) and NAMES[coin] in (ev.get("title") or "").lower():
            seen.add(ev["slug"]); out.append(ev); log[how] += 1
    for slug, kind in candidate_slugs(coin, start, end):
        add(event_by_slug(slug), "slug_hits")
    full = {"BTC": "Bitcoin", "ETH": "Ethereum", "SOL": "Solana"}[coin]
    queries = [(f"What price will {full} hit", 20)] + [(f"What price will {full} hit in {m.title()}", 2) for m in MONTHS]
    for q, pages in queries:
        for slug in search(q, pages):
            log["search_results"] += 1
            if slug not in seen and slug.startswith(f"what-price-will-{NAMES[coin]}-hit"):
                add(event_by_slug(slug), "search_hits")
    return out, log


LEVEL = re.compile(r"(reach|dip to|dip below|fall to|drop to|hit|above|below|↑|↓)\s*\$?\s*([\d,]+(?:\.\d+)?)\s*(k)?", re.I)


def parse_market(m):
    """-> (side 'reach'/'dip', level) from question / groupItemTitle, or None."""
    for txt in (m.get("question") or "", m.get("groupItemTitle") or ""):
        mt = LEVEL.search(txt)
        if not mt: continue
        word = mt.group(1).lower()
        side = "dip" if word in ("dip to", "dip below", "fall to", "drop to", "below", "↓") else "reach"
        lvl = float(mt.group(2).replace(",", "")) * (1000 if mt.group(3) else 1)
        return side, lvl
    return None


def loads(x):
    if x is None: return None
    return json.loads(x) if isinstance(x, str) else x


def resolution(m):
    """1 if YES won, 0 if NO won, None if unresolved."""
    try:
        outs = [o.lower() for o in loads(m.get("outcomes"))]; px = [float(v) for v in loads(m.get("outcomePrices"))]
    except (TypeError, ValueError):
        return None
    if not m.get("closed") or len(px) != 2: return None
    yes = px[outs.index("yes")] if "yes" in outs else px[0]
    return 1 if yes > 0.99 else 0 if yes < 0.01 else None


def yes_token(m):
    toks = loads(m.get("clobTokenIds")); outs = [o.lower() for o in (loads(m.get("outcomes")) or ["yes", "no"])]
    if not toks: return None, None
    i = outs.index("yes") if "yes" in outs else 0
    return str(toks[i]), str(toks[1 - i]) if len(toks) > 1 else None


PRICES_V2 = PRICES_URLS[0]


def _v2(params):
    out, cursor = [], None
    while True:
        q = dict(params, **({"cursor": cursor} if cursor else {}))
        res = _c.get(PRICES_V2, params=q)
        out += [(int(x["timestamp"]), float(x["price"])) for x in res.get("data", []) if x.get("resolution_seconds")]
        pg = res.get("pagination") or {}
        if not pg.get("has_more") or not pg.get("next_cursor"): return out
        cursor = pg["next_cursor"]


def price_history(token, start_ts, end_ts, hourly=True):
    """[(t, p)] YES-price history from data-api /v2/prices-history (timestamps are point-in-time: checked that the
    12 h series equals the hourly series at the same timestamps). hourly=True: bucketSeconds=3600 over 15-day
    start/end chunks (the API's maximum span); falls back to interval=max (12 h buckets). Points flagged
    resolution_seconds=0 (a terminal sentinel at price 0) are dropped. Returns (points, method)."""
    p = cache_path("polymarket", "prices_v2", f"{token[:24]}_{key_of(token, hourly)}.json")
    got = load_cached(p)
    if got is not None: return [tuple(x) for x in got["h"]], got["method"]
    hist, method = [], "none"
    if hourly:
        t = int(start_ts)
        try:
            while t < end_ts:
                e = min(int(end_ts), t + 15 * 86400 - 1)
                hist += _v2(dict(tokenId=token, start=t, end=e, bucketSeconds=3600))
                t = e + 1
            method = "data-api v2 start/end 15-day chunks, bucketSeconds=3600"
        except requests.HTTPError:
            hist = []
    if not hist:
        try:
            hist = [x for x in _v2(dict(tokenId=token, interval="max")) if start_ts <= x[0] <= end_ts]
            method = "data-api v2 interval=max (12 h buckets)"
        except requests.HTTPError:
            hist = []
    hist = sorted(set(hist)); method = method if hist else "none"
    if end_ts < datetime.now(timezone.utc).timestamp() - 86400: save_cached(p, dict(h=hist, method=method))
    return hist, method

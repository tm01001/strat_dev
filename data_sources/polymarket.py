"""Polymarket public read-only APIs: Gamma (events/markets metadata) and CLOB prices-history. No auth, no orders.

Discovery of "What price will Bitcoin/Ethereum/Solana hit ..." ladders: candidate slugs per month/year, plus Gamma's
public search; every hit is re-read by slug so all markets come with clobTokenIds, outcomes and resolution.
Price history: GET clob /prices-history?market=<YES token id>; resolved markets sometimes return an empty history for
interval=max, so several parameter sets are tried in order and the one that worked is recorded.
"""
import json, re
from datetime import date, datetime, timedelta, timezone
import requests
from .http import Client, cache_path, load_cached, save_cached, key_of

GAMMA, CLOB = "https://gamma-api.polymarket.com", "https://clob.polymarket.com"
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


def classify(ev):
    t = (ev.get("title") or "").lower()
    if not TITLE.search(t): return None
    if any(mn in t for mn in MONTHS): return "monthly"
    if re.search(r"\b(20\d\d)\b", t) or "before" in t: return "yearly"
    if "week" in t or "today" in t: return None
    return None


def discover(coin, start, end):
    """All monthly/yearly 'What price will <coin> hit' events touching [start, end]. Returns (events, log)."""
    seen, out, log = set(), [], dict(slug_hits=0, search_hits=0, searched=0)
    for slug, kind in candidate_slugs(coin, start, end):
        ev = event_by_slug(slug)
        if ev and ev.get("slug") not in seen and classify(ev):
            seen.add(ev["slug"]); out.append(ev); log["slug_hits"] += 1
    full = {"BTC": "Bitcoin", "ETH": "Ethereum", "SOL": "Solana"}[coin]
    for q in (f"What price will {full} hit", f"what price will {full.lower()} hit in"):
        for slug in search(q):
            log["searched"] += 1
            if slug in seen: continue
            ev = event_by_slug(slug)
            if ev and classify(ev) and NAMES[coin] in (ev.get("title") or "").lower():
                seen.add(slug); out.append(ev); log["search_hits"] += 1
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


def price_history(token, start_ts, end_ts):
    """[(t, p)] for a YES token. Tries several parameter sets; returns (points, method)."""
    p = cache_path("polymarket", "prices", f"{token[:24]}_{key_of(token)}.json")
    got = load_cached(p)
    if got is not None: return [tuple(x) for x in got["h"]], got["method"]
    attempts = [("interval=max&fidelity=60", dict(interval="max", fidelity=60)),
                ("startTs/endTs&fidelity=60", dict(startTs=int(start_ts), endTs=int(end_ts), fidelity=60)),
                ("interval=max&fidelity=720", dict(interval="max", fidelity=720)),
                ("startTs/endTs&fidelity=720", dict(startTs=int(start_ts), endTs=int(end_ts), fidelity=720)),
                ("interval=max&fidelity=1440", dict(interval="max", fidelity=1440))]
    hist, method = [], "none"
    for name, params in attempts:
        try:
            res = _c.get(f"{CLOB}/prices-history", params=dict(market=token, **params))
        except requests.HTTPError:
            continue
        h = res.get("history") or []
        if h:
            hist, method = [(int(x["t"]), float(x["p"])) for x in h], name; break
    if not hist:                                    # last resort: 7-day chunks at hourly fidelity
        t = int(start_ts); chunk = []
        while t < end_ts:
            try:
                res = _c.get(f"{CLOB}/prices-history", params=dict(market=token, startTs=t, endTs=min(int(end_ts), t + 7 * 86400), fidelity=60))
                chunk += [(int(x["t"]), float(x["p"])) for x in (res.get("history") or [])]
            except requests.HTTPError:
                pass
            t += 7 * 86400
        if chunk: hist, method = sorted(set(chunk)), "7-day chunks startTs/endTs&fidelity=60"
    if end_ts < datetime.now(timezone.utc).timestamp() - 86400: save_cached(p, dict(h=hist, method=method))
    return hist, method

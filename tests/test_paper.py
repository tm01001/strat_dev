"""Offline tests for model/paper.py (the paper trading book): fills, sizing, settlement, replay, robustness to repeated
runs. Polymarket calls are stubbed."""
import json
import math
import os
from datetime import date, datetime, timedelta, timezone

import pandas as pd
import pytest

import paper
import monitor as mon

RATE = 0.01
CFG = dict(start_usd=90000, coins=["BTC", "ETH", "SOL"], entry_hour_utc=12, alert_book="main",
           books=[dict(id="main", name="m", stake_pct=3, market_cap_pct=10, fill="depth", scope="tested", headline=True),
                  dict(id="top3", name="t", stake_pct=3, market_cap_pct=10, fill="top", scope="tested"),
                  dict(id="one", name="o", stake_pct=1, market_cap_pct=None, fill="depth", scope="tested"),
                  dict(id="untested", name="u", stake_pct=3, market_cap_pct=10, fill="depth", scope="all")])
CFG_MON = dict(taker_fee_rate=RATE, min_edge_c=0.25)
T0 = datetime(2026, 12, 20, 12, 30, tzinfo=timezone.utc)


def market_rule(backtest="R3c:stressed"):
    return dict(rule="market_edge", min_edge_c=1.0, backtest=backtest, label="Stressed: bid - fee - fair >= 1c")


def best(key, mid, bid_c, fair_c, kind="monthly", note=None, coin="BTC"):
    fee_c = RATE * bid_c / 100 * (1 - bid_c / 100) * 100
    return dict(coin=coin, key=key, market_id=mid, yes_token=f"tok{mid}", ladder="What price will Bitcoin hit in December?",
                kind=kind, event=key.split("|")[0], url="https://polymarket.com/event/x", side="Reach", level=60000.0,
                label="$60k", window_end="2027-01-01T05:00:00Z", days_left=11.7, bid_c=bid_c, ask_c=bid_c + 1,
                fair_c=fair_c, fee_c=fee_c, best_edge_c=bid_c - fee_c - fair_c, best_rule="Stressed", rule_note=note)


def blocks(bests_by_coin, rule=None):
    return {c: dict(best=b, best_rule=rule or market_rule(), regime=dict(regime="Stressed"), errors=[], ladders=[])
            for c, b in bests_by_coin.items()}


class Poly:
    """Stub Gamma /markets and CLOB /books."""
    def __init__(self):
        self.markets, self.books, self.calls = {}, {}, []

    def market(self, mid, bid, ask, closed=False, no_price=None, closed_time=None):
        m = dict(id=mid, bestBid=bid, bestAsk=ask, closed=closed, outcomes=json.dumps(["Yes", "No"]))
        if closed:
            m["outcomePrices"] = json.dumps([str(1 - no_price), str(no_price)]); m["closedTime"] = closed_time
        self.markets[mid] = m

    def get(self, url, params):
        self.calls.append(("get", url))
        ids = [v for k, v in params if k == "id"]; closed = ("closed", "true") in params
        return [m for i, m in self.markets.items() if i in ids and bool(m["closed"]) == closed]

    def post(self, url, body):
        self.calls.append(("post", url))
        return [dict(asset_id=b["token_id"], bids=[dict(price=str(p), size=str(s)) for p, s in self.books.get(b["token_id"], [])],
                     asks=[]) for b in body]


# ---------------------------------------------------------------- pieces
def test_fee_limit_and_walk():
    sig = dict(min_edge_c=1.0, fair_c=7.9, rule_kind="market_edge")
    lim = paper.limit_price(sig, RATE)
    # the limit is the lowest 0.1c price that passes; one tick below fails
    assert paper.passes(lim, sig, RATE) and not paper.passes(lim - 0.001, sig, RATE)
    assert abs(lim - 0.090) < 1e-9
    bids = [(0.10, 23.5), (0.09, 5000.0), (0.08, 99999.0)]
    usd, sh, avg = paper.walk_book(bids, lim, 1000.0, RATE)
    c10, c09 = 1 - 0.10 + paper.fee(0.10, RATE), 1 - 0.09 + paper.fee(0.09, RATE)
    assert abs(usd - 1000) < 1e-6 and abs(sh - (23.5 + (1000 - 23.5 * c10) / c09)) < 1e-6
    assert 0.09 < avg < 0.10
    # the 8c level fails the rule: a big order stops at the 9c level
    usd, sh, _ = paper.walk_book(bids, lim, 1e7, RATE)
    assert abs(sh - 5023.5) < 1e-6
    # under Polymarket's 5-share minimum nothing fills
    assert paper.walk_book([(0.10, 3.0)], lim, 1000.0, RATE) == (0.0, 0.0, None)
    sh, usd, lv = paper.depth_at(bids, lim, RATE)
    assert abs(sh - 5023.5) < 1e-9 and lv == "0.1:23.5|0.09:5000"


def test_two_hurdle_limit_uses_view_and_fair():
    sig = dict(min_edge_c=0.25, fair_c=5.0, q_view_c=6.0, wick_c=0.3, rule_kind="two_hurdles")
    lim = paper.limit_price(sig, RATE)
    assert paper.passes(lim, sig, RATE) and not paper.passes(lim - 0.001, sig, RATE)
    assert lim * 100 - paper.fee(lim, RATE) * 100 - 6.0 - 0.3 >= 0.25 - 1e-9


def test_resolution_reads_final_prices_only():
    yes = dict(closed=True, outcomes='["Yes", "No"]', outcomePrices='["1", "0"]')
    no = dict(closed=True, outcomes='["Yes", "No"]', outcomePrices='["0", "1"]')
    pending = dict(closed=True, outcomes='["Yes", "No"]', outcomePrices='["0.97", "0.03"]')
    assert paper.resolution(yes) == ("touched", 0.0) and paper.resolution(no) == ("not touched", 1.0)
    assert paper.resolution(pending) is None and paper.resolution(dict(closed=False)) is None


def test_stats_match_backtest_definitions():
    v = [100.0, 101.0, 100.5, 102.0] * 10
    s = paper.stats(v, 100.0, min_days=30)
    path = [100.0] + v
    dr = [b / a - 1 for a, b in zip(path, path[1:])]
    m = sum(dr) / len(dr); sd = math.sqrt(sum((x - m) ** 2 for x in dr) / (len(dr) - 1))
    assert abs(s["sharpe"] - m * 365 / (sd * math.sqrt(365))) < 1e-9
    assert abs(s["max_drawdown_pct"] - (100 / 102 - 1) * 100) < 1e-9          # 102 -> 100 is the worst fall
    assert paper.stats(v[:10], 100.0, min_days=30)["sharpe"] is None        # too short: no annualised figures


# ---------------------------------------------------------------- the book
def setup_day1(tmp_path):
    pm = Poly()
    pm.market("1", 0.10, 0.11); pm.market("2", 0.20, 0.21); pm.market("3", 0.30, 0.31)
    pm.books = {"tok1": [(0.10, 20000.0)], "tok2": [(0.20, 10.0)], "tok3": [(0.30, 50000.0)]}
    b = blocks({"BTC": [best("evA|R60000.0", "1", 10.0, 8.0), best("evW|R70000.0", "3", 30.0, 28.0, kind="weekly",
                                                                    note="rule untested on weekly ladders")],
                "ETH": [best("evB|R3000.0", "2", 20.0, 18.0, coin="ETH")], "SOL": []})
    res = paper.step(b, T0, CFG, CFG_MON, str(tmp_path), get=pm.get, post=pm.post)
    return pm, b, res


def test_day1_fills_by_book(tmp_path):
    pm, b, res = setup_day1(tmp_path)
    log = paper.load(str(tmp_path))
    f = log["fills"].set_index("fill_id")
    sub = 30000.0                                                      # 90k over three coins
    a = f.loc["2026-12-20|BTC|evA|R60000.0|main"]
    assert a.wanted_usd == pytest.approx(0.03 * sub) and a.filled_usd == pytest.approx(900, abs=0.01)
    # thin book: the ETH market fills only its 10 shares (> 5-share minimum)
    e = f.loc["2026-12-20|ETH|evB|R3000.0|main"]
    assert e.shares == pytest.approx(10) and "depth" in e.limited_by
    # top-of-book book fills the whole stake at the signal's bid
    t = f.loc["2026-12-20|ETH|evB|R3000.0|top3"]
    assert t.filled_usd == pytest.approx(900) and t.avg_yes_c == pytest.approx(20)
    # the weekly signal is traded only by the 'all' book
    assert "2026-12-20|BTC|evW|R70000.0|main" not in f.index and "2026-12-20|BTC|evW|R70000.0|untested" in f.index
    # 1% book
    assert f.loc["2026-12-20|BTC|evA|R60000.0|one"].wanted_usd == pytest.approx(300)
    assert len(log["days"]) == 3 and set(log["days"].coin) == {"BTC", "ETH", "SOL"}
    # alerts: one event per fill
    assert sum(e["type"] == "paper fill" for e in res["events"]) == int((log["fills"].shares > 0).sum())


def test_repeat_runs_add_nothing(tmp_path):
    pm, b, _ = setup_day1(tmp_path)
    sizes = {n: os.path.getsize(tmp_path / f"{n}.csv") for n in ("fills", "signals", "marks", "days")}
    res = paper.step(b, T0 + timedelta(hours=1), CFG, CFG_MON, str(tmp_path), get=pm.get, post=pm.post)
    assert res["events"] == []
    assert sizes == {n: os.path.getsize(tmp_path / f"{n}.csv") for n in sizes}
    # duplicated lines (e.g. a union merge of two runs) and a stray header are dropped on load
    p = tmp_path / "fills.csv"
    txt = p.read_text().splitlines()
    p.write_text("\n".join(txt + txt) + "\n")
    assert len(paper.load(str(tmp_path))["fills"]) == len(txt) - 1


def test_before_entry_hour_no_step(tmp_path):
    pm = Poly(); pm.market("1", 0.10, 0.11); pm.books = {"tok1": [(0.10, 1e5)]}
    b = blocks({"BTC": [best("evA|R60000.0", "1", 10.0, 8.0)], "ETH": [], "SOL": []})
    paper.step(b, T0.replace(hour=11), CFG, CFG_MON, str(tmp_path), get=pm.get, post=pm.post)
    assert len(paper.load(str(tmp_path))["fills"]) == 0
    # a failed coin is retried by a later run the same day
    b["ETH"]["failed"] = True
    paper.step(b, T0, CFG, CFG_MON, str(tmp_path), get=pm.get, post=pm.post)
    assert set(paper.load(str(tmp_path))["days"].coin) == {"BTC", "SOL"}


def test_market_cap_and_cash(tmp_path):
    pm = Poly(); pm.market("1", 0.10, 0.11); pm.books = {"tok1": [(0.10, 1e6)]}
    b = blocks({"BTC": [best("evA|R60000.0", "1", 10.0, 8.0)], "ETH": [], "SOL": []})
    for d in range(5):
        paper.step(b, T0 + timedelta(days=d), CFG, CFG_MON, str(tmp_path), get=pm.get, post=pm.post)
    f = paper.load(str(tmp_path))["fills"]
    m = f[f.book == "main"].sort_values("date")
    # 3% a day into one market: the 10% cap (marked) leaves only a partial 4th entry and next to nothing after
    # (the cap counts the position at the mid, a little below its cost, so a few dollars of room reopen)
    assert (m.capped_usd.iloc[:3] == m.wanted_usd.iloc[:3]).all()
    assert 0 < m.capped_usd.iloc[3] < m.wanted_usd.iloc[3] and m.capped_usd.iloc[4] < 0.01 * m.wanted_usd.iloc[4]
    assert "market cap" in m.limited_by.iloc[4]
    st = paper.replay(paper.load(str(tmp_path)))["main"]
    held = st["pos"][("BTC", "1")]["shares"] * (1 - 0.105)
    assert held <= 0.10 * 30000 * 1.001
    one = f[f.book == "one"]
    assert (one.capped_usd == one.wanted_usd).all()                 # 1% book has no cap


def test_settlement_pays_out_and_curve(tmp_path):
    pm, b, _ = setup_day1(tmp_path)
    # day 2: market 1 resolves NO (not touched), market 2 is touched
    pm.market("1", None, None, closed=True, no_price=1.0, closed_time="2026-12-21 05:00:10.1+00")
    pm.market("2", None, None, closed=True, no_price=0.0, closed_time="2026-12-21 03:00:00+00")
    res = paper.step(b, T0 + timedelta(days=1, hours=-6), CFG, CFG_MON, str(tmp_path), get=pm.get, post=pm.post)
    sett = [e for e in res["events"] if e["type"] == "paper settlement"]
    assert {e["outcome"] for e in sett} == {"not touched", "touched"}
    log = paper.load(str(tmp_path))
    st = paper.replay(log)
    f = log["fills"]
    for book in ("main", "top3"):
        s = st[book]
        assert ("BTC", "1") not in s["pos"] and ("ETH", "2") not in s["pos"]
        fb = f[(f.book == book) & (f.market_id == "1")].iloc[0]
        won = next(x for x in s["closed"] if x["market_id"] == "1")
        assert won["pnl_usd"] == pytest.approx(fb.shares - fb.filled_usd)
        lost = next(x for x in s["closed"] if x["market_id"] == "2")
        assert lost["pnl_usd"] == pytest.approx(-f[(f.book == book) & (f.market_id == "2")].filled_usd.iloc[0])
    # a second sighting of the same resolution changes nothing
    again = paper.step(b, T0 + timedelta(days=1, hours=-5), CFG, CFG_MON, str(tmp_path), get=pm.get, post=pm.post)
    assert again["events"] == [] and len(paper.load(str(tmp_path))["settlements"]) == 2
    # curve: day 2's value = start + realised P&L of the settled markets (the weekly one is held only by 'untested')
    cv = paper.curve(log, CFG, date(2026, 12, 21))
    v = cv[(cv.book == "main") & (cv.date == "2026-12-21")].value.sum()
    assert v == pytest.approx(90000 + sum(x["pnl_usd"] for x in st["main"]["closed"]), abs=0.01)
    js = paper.page_json(log, CFG, T0 + timedelta(days=1, hours=-5))
    mb = next(x for x in js["books"] if x["id"] == "main")
    assert mb["stats"]["settled"] == 2 and mb["stats"]["won"] == 1 and mb["stats"]["lost"] == 1
    assert mb["stats"]["value"] == pytest.approx(v, abs=0.01)
    assert js["missed_days"] == {"BTC": 0, "ETH": 0, "SOL": 0}
    json.dumps(js)                                                 # serialisable


def test_monitor_alert_text_for_paper_events():
    t = mon.alert_text(dict(type="paper fill", coin="BTC", market="Reach $60k", ladder="December", filled_usd=900.0,
                            wanted_usd=900.0, avg_yes_c=10.0, edge_c=1.9, limited_by=""))
    assert t.startswith("Paper book: sold YES BTC Reach $60k") and "$900" in t
    t = mon.alert_text(dict(type="paper settlement", coin="BTC", key="ev|R60000.0", outcome="not touched", pnl_usd={"main": 98.5}))
    assert "settled not touched" in t and "main $+98" in t

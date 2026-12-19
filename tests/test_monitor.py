"""Offline tests for model/monitor.py helpers (no network)."""
import json
import math
import os
from datetime import datetime, timedelta, timezone

import monitor as mon

ROOT = mon.ROOT

NOW = datetime(2026, 12, 19, 9, 30, tzinfo=timezone.utc)


def test_kind_of_titles():
    assert mon.kind_of("What price will Bitcoin hit in December?") == "monthly"
    assert mon.kind_of("What price will Bitcoin hit in 2026?") == "yearly"
    assert mon.kind_of("What price will Ethereum hit December 14-20?") == "weekly"
    assert mon.kind_of("What price will Solana hit on December 19?") == "daily"
    assert mon.kind_of("Bitcoin above 100k on Friday?") is None


def _chain(vols):
    """Synthetic chain: {expiry: options} with a flat smile per expiry (vol in %), forward 100."""
    out = {}
    for days, vol in vols.items():
        exp = NOW + timedelta(days=days)
        out[exp] = [dict(K=K, cp="P" if K < 100 else "C", mark_iv=vol, bid=0.01, ask=0.012, F=100.0)
                    for K in (70, 80, 90, 95, 100, 105, 110, 120, 130)]
    return out


def test_atm30_interpolates_total_variance():
    v, how = mon.atm30(_chain({20: 50.0, 40: 70.0}), NOW)
    w20, w40 = 0.5 ** 2 * 20, 0.7 ** 2 * 40          # total variance in vol^2 * days
    expect = math.sqrt((w20 + (w40 - w20) * 0.5) / 30) * 100
    assert how == "interpolated" and abs(v - expect) < 1e-6


def test_atm30_flags_extrapolation():
    v, how = mon.atm30(_chain({7: 60.0, 14: 60.0}), NOW)
    assert how.startswith("extrapolated") and abs(v - 60.0) < 1e-6


def test_otm_quotes_and_choose_expiry():
    chain = _chain({1: 55.0, 3: 60.0, 10: 65.0})
    F, otm = mon.otm_quotes(chain[NOW + timedelta(days=3)])
    assert F == 100.0 and all((q[1] == "P") == (q[0] < F) for q in otm) and len(otm) == 9
    exp, F2, otm2 = mon.choose_expiry(chain, NOW + timedelta(days=2), min_quotes=8)
    assert exp == NOW + timedelta(days=3)                 # first expiry at or after the window end
    exp, _, _ = mon.choose_expiry(chain, NOW + timedelta(days=2), min_quotes=10)
    assert exp is None                                     # not enough quotes anywhere


def test_iso_and_rounding():
    assert mon.iso("2026-12-18T17:57:07.123Z") == datetime(2026, 12, 18, 17, 57, 7, 123000, tzinfo=timezone.utc)
    assert mon.iso("2026-12-31") == datetime(2026, 12, 31, tzinfo=timezone.utc)
    assert mon.iso(None) is None and mon.iso("garbage") is None
    assert mon.r2(float("nan")) is None and mon.r2("x") is None and mon.r2(1.23456, 3) == 1.235


def test_best_bet_rule_by_regime():
    cfg = dict(min_edge_c=0.25, best_bet_rules={"Stressed": {"rule": "market_edge", "min_edge_c": 1.0}})
    st, calm = mon.best_rule("Stressed", cfg), mon.best_rule("Calm", cfg)
    assert st["rule"] == "market_edge" and st["min_edge_c"] == 1.0
    assert calm["rule"] == "two_hurdles" and calm["min_edge_c"] == 0.25
    assert mon.best_rule(None, cfg)["rule"] == "two_hurdles"
    row = lambda me, ve, both: dict(market_edge_c=me, market_ret_pct_day=me / 90 * 100 / 10, edge_view_c=ve, ret_pct_day=0.01,
                                    pass_both=both, status="Market only")
    # Stressed: market edge >= 1c decides, the view hurdle is ignored
    assert mon.apply_best_rule(row(1.2, -3.0, False), st, False)["best_bet"]
    assert not mon.apply_best_rule(row(0.996, 2.0, True), st, False)["best_bet"]
    assert not mon.apply_best_rule(row(1.5, 2.0, True), st, True)["best_bet"]          # near touch: never
    r = mon.apply_best_rule(row(1.2, -3.0, False), st, False)
    assert r["best_edge_c"] == 1.2 and "Stressed" in r["best_rule"]
    # other regimes: unchanged two-hurdle rule
    assert mon.apply_best_rule(row(0.1, 0.3, True), calm, False)["best_bet"]
    assert not mon.apply_best_rule(row(3.0, 0.2, True), calm, False)["best_bet"]
    assert not mon.apply_best_rule(row(3.0, 0.5, False), calm, False)["best_bet"]


def test_strategy_backtest_for_live_rule():
    """The page's strategy panel reads each live rule's backtest, and the account running exactly the live rules."""
    cfg = json.load(open(os.path.join(ROOT, "config", "monitor.json")))
    st, tu, td = (mon.best_rule(g, cfg) for g in ("Stressed", "Trending up", "Trending down"))
    assert st["backtest"] == "R3c:stressed" and st["name"].startswith("Sell YES") and st["max_days"] is None
    assert tu["backtest"] == td["backtest"] == "E14:trend" and tu["max_days"] == 14
    assert mon.best_rule("Calm", cfg)["backtest"] is None
    B = mon.backtest_json(cfg)
    S = B["strategies"]["R3c:stressed"]["by_coin"]
    assert set(S) == {"BTC", "ETH", "SOL", "All coins"}
    assert S["All coins"]["trades"] == 790 and abs(S["All coins"]["pnl_c"] - 8.69) < 0.01 and S["All coins"]["t_stat"] > 4
    E = B["strategies"]["E14:trend"]["by_coin"]["All coins"]
    assert E["trades"] == 116 and abs(E["pnl_c"] - 12.61) < 0.01
    book = B["live_book"]["by_coin"]["All coins"]                     # R3c in Stressed + E14 in trends
    assert abs(book["final_usd"] - 14100) < 50 and abs(book["sharpe"] - 1.70) < 0.01
    # with only the Stressed rule live, the account is R3c's own
    only = dict(cfg, best_bet_rules={"Stressed": cfg["best_bet_rules"]["Stressed"]})
    assert abs(mon.backtest_json(only)["live_book"]["by_coin"]["All coins"]["final_usd"] - 13220) < 50


def test_trending_rule_window_and_untested_kinds():
    cfg = json.load(open(os.path.join(ROOT, "config", "monitor.json")))
    tu = mon.best_rule("Trending up", cfg)
    row = lambda me: dict(market_edge_c=me, market_ret_pct_day=0.1, edge_view_c=-1.0, ret_pct_day=0.0, pass_both=False, status="")
    assert mon.apply_best_rule(row(1.5), tu, False, 13.9, "monthly")["best_bet"]
    r = mon.apply_best_rule(row(1.5), tu, False, 14.2, "monthly")
    assert not r["best_bet"] and "window ends in 14.2 days" in r["status"]
    assert not mon.apply_best_rule(row(0.9), tu, False, 5, "monthly")["best_bet"]
    assert not mon.apply_best_rule(row(1.5), tu, False, None, "monthly")["best_bet"]      # unknown window: no
    w = mon.apply_best_rule(row(1.5), tu, False, 3, "weekly")
    assert w["best_bet"] and w["rule_note"] == "rule untested on weekly ladders"
    assert mon.apply_best_rule(row(1.5), tu, False, 3, "monthly")["rule_note"] is None
    assert mon.apply_best_rule(row(1.5), mon.best_rule("Stressed", cfg), False, 40, "monthly")["best_bet"]  # no window in Stressed

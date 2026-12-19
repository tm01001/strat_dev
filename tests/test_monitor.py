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
    """The page's strategy panel reads the live rule's backtest from reports/vf_*.csv by its id."""
    cfg = json.load(open(os.path.join(ROOT, "config", "monitor.json")))
    st = mon.best_rule("Stressed", cfg)
    assert st["backtest"] == "R3c:stressed" and st["name"].startswith("Sell YES")
    assert mon.best_rule("Trending down", cfg)["backtest"] is None
    S = mon.backtest_json(cfg)["strategies"]["R3c:stressed"]["by_coin"]
    assert set(S) == {"BTC", "ETH", "SOL", "All coins"}
    allc = S["All coins"]
    assert allc["trades"] == 790 and abs(allc["pnl_c"] - 8.69) < 0.01 and allc["t_stat"] > 4
    assert 13000 < allc["final_usd"] < 13500 and abs(allc["sharpe"] - 1.47) < 0.01

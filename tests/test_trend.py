"""Trending-regime rules: trend direction, rule masks, buy/sell P&L, the YES/NO account simulation, Part B helpers."""
from datetime import date, timedelta
import numpy as np
import pandas as pd
import pytest
import trend_bt as tb
import trend_history as th
import viewfree_bt as vf
from touchlib import fee


def test_with_trend():
    w = th.with_trend(["Trending up", "Trending up", "Trending down", "Trending down", "Stressed", "Calm"],
                      ["Reach", "Dip", "Reach", "Dip", "Reach", "Dip"])
    assert w[:4].tolist() == [1.0, 0.0, 0.0, 1.0]
    assert np.isnan(w[4]) and np.isnan(w[5])


def panel(rows):
    """rows: (regime, side, p_mid, q_lv, T_days, resolution) -> a minimal band panel."""
    df = pd.DataFrame(rows, columns=["regime", "side", "p_mid", "q_lv", "T_days", "resolution"])
    n = len(df)
    df["binance_hit_after"] = False; df["kind"] = "monthly"; df["coin"] = "BTC"
    df["market_id"] = [f"M{i}" for i in range(n)]; df["event"] = "ev"; df["date"] = "2025-03-03"
    df["window_end"] = "2025-04-01T03:59:59+00:00"
    return df


def test_legs_frame_pnl():
    fr = tb.legs_frame(panel([("Trending up", "Reach", 0.30, 0.25, 10, 1.0), ("Trending down", "Reach", 0.30, 0.25, 10, 0.0)]))
    x = fr[fr.half_spread_c == 1.0].reset_index(drop=True)
    bid, ask = 0.29, 0.31
    assert x.edge.iloc[0] == pytest.approx(bid - fee(bid) - 0.25)
    assert x.bedge.iloc[0] == pytest.approx(0.25 - ask - fee(ask))
    assert x.pnl_sell.tolist() == pytest.approx([bid - fee(bid) - 1, bid - fee(bid)])
    assert x.pnl_buy.tolist() == pytest.approx([1 - ask - fee(ask), -ask - fee(ask)])
    assert x.trend_side.tolist() == ["with trend", "against trend"]


def test_rule_masks():
    rows = [("Trending up", "Dip", 0.20, 0.17, 20, 0.0),     # against trend, sell edge ~1.8c
            ("Trending up", "Reach", 0.20, 0.175, 20, 0.0),  # with trend, sell edge ~1.3c: T1c yes, B2 no
            ("Trending up", "Reach", 0.20, 0.16, 10, 0.0),   # with trend, sell edge ~2.8c: B2 yes, B3 no
            ("Trending down", "Dip", 0.20, 0.25, 5, 1.0),    # with trend, ask 21c + fee below fair 25c: buy (C1, C1c)
            ("Trending down", "Reach", 0.20, 0.21, 5, 0.0),  # against trend, sell edge < 0
            ("Calm", "Reach", 0.20, 0.10, 5, 0.0)]           # not a trending day: never traded
    fr = tb.legs_frame(panel(rows))
    fr = fr[fr.half_spread_c == 1.0]
    got = {rid: set(zip(t.market_id, t.leg)) for rid, t in ((r, tb.rule_trades(fr, r)) for r in tb.RULES)}
    S = lambda *ix: {(f"M{i}", "sell") for i in ix}
    B = lambda *ix: {(f"M{i}", "buy") for i in ix}
    assert got["T0"] == S(0, 1, 2, 3, 4)
    assert got["T1c"] == S(0, 1, 2)
    assert got["A0"] == S(0, 4) and got["A1"] == S(0) and got["A1c"] == S(0)
    assert got["B2"] == S(0, 2) and got["B3"] == S(0)
    assert got["C0"] == B(1, 2, 3) and got["C1"] == B(3) and got["C1c"] == B(3)
    assert got["D1c"] == S(0, 1, 2) | B(3) and got["D2c"] == S(0) | B(3)
    assert got["E14"] == S(2) and got["E7"] == set()


def test_simulate_legs_matches_no_only():
    d0 = date(2025, 1, 1); cal = [d0 + timedelta(days=i) for i in range(10)]
    marks = {("A", cal[i]): 0.10 for i in range(5)} | {("B", cal[i]): 0.20 for i in range(3)}
    settle = {"A": (cal[5], 1.0), "B": (cal[3], 0.0)}
    e_no = {cal[0]: [("A", 0.91), ("B", 0.81)], cal[1]: [("A", 0.91)]}
    e_legs = {d: [(m, "NO", c) for m, c in v] for d, v in e_no.items()}
    a = vf.simulate(e_no, marks, settle, cal, start_cash=10000.0)
    b = tb.simulate_legs(e_legs, marks, settle, cal, start_cash=10000.0)
    assert np.allclose(a.value, b.value) and np.allclose(a.cash, b.cash)


def test_simulate_legs_yes():
    d0 = date(2025, 1, 1); cal = [d0 + timedelta(days=i) for i in range(6)]
    # B: YES bought at 21c (cost incl. fee 0.2117), mid 20c then 40c; touched -> YES pays $1 on day 3
    marks = {("B", cal[0]): 0.20, ("B", cal[1]): 0.40, ("B", cal[2]): 0.40}
    settle = {"B": (cal[3], 0.0)}
    out = tb.simulate_legs({cal[0]: [("B", "YES", 0.2117)]}, marks, settle, cal, start_cash=10000.0)
    sh = 100 / 0.2117
    assert out.value.iloc[0] == pytest.approx(9900 + sh * 0.20)
    assert out.value.iloc[1] == pytest.approx(9900 + sh * 0.40)
    assert out.value.iloc[3] == pytest.approx(9900 + sh)                    # touched: $1 per YES share
    assert out.open_value.iloc[-1] == pytest.approx(0.0)


def test_hours_window():
    t0 = 1_700_000_000_000 - 1_700_000_000_000 % 3_600_000
    ts = np.arange(t0, t0 + 10 * 3_600_000, 3_600_000)
    df = pd.DataFrame(dict(ts=ts, open=np.arange(10.0), high=np.arange(10.0) + 0.5, low=np.arange(10.0) - 0.5, close=np.arange(10.0)))
    h = th.Hours(df)
    assert h.open_at(int(ts[2])) == 2.0 and h.open_at(int(ts[2]) + 1) is None
    hi, lo, cov = h.extremes(int(ts[2]), int(ts[5]))                    # bars opening at hours 2, 3, 4
    assert (hi, lo, cov) == (4.5, 1.5, 1.0)

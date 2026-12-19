"""Risk caps: with no caps the simulation matches stakes_bt; entry rules, each cap, Kelly sizing, the cut order."""
from datetime import date, timedelta
import numpy as np
import pytest
import caps_bt as cb
import stakes_bt as sb

D0 = date(2025, 1, 1)
CAL = [D0 + timedelta(days=i) for i in range(10)]


def run(ent, marks, settle, side, var, cash=10000.0):
    return cb.simulate_caps(ent, marks, settle, side, CAL, var, start_cash=cash)


def test_no_caps_matches_stakes():
    marks = {("A", CAL[i]): 0.10 for i in range(5)} | {("B", CAL[i]): 0.20 for i in range(3)}
    settle = {"A": (CAL[5], 1.0), "B": (CAL[3], 0.0)}
    side = {"A": "Reach", "B": "Dip"}
    ent = {CAL[0]: [("A", 0.91, 0.02, 0.09), ("B", 0.81, 0.02, 0.19)], CAL[1]: [("A", 0.91, 0.02, 0.09)]}
    for size in ("1%", "7%"):
        a = run(ent, marks, settle, side, cb.Variant(size=size))
        b = sb.simulate({d: [(m, c) for m, c, _, _ in v] for d, v in ent.items()}, marks, settle, side, CAL,
                        stake_pct=float(size[:-1]) / 100)
        assert np.allclose(a.value, b.value) and np.allclose(a.cash, b.cash) and (a.capped == b.capped).all()


def test_entry_rules():
    marks = {("A", d): 0.10 for d in CAL}
    settle = {"A": (CAL[9], 1.0)}
    side = {"A": "Reach"}
    ent = {CAL[0]: [("A", 0.91, 0.010, 0.09)], CAL[1]: [("A", 0.91, 0.015, 0.09)], CAL[2]: [("A", 0.91, 0.021, 0.09)]}
    n = lambda v: int((run(ent, marks, settle, side, v).placed > 0).sum())
    assert n(cb.Variant(size="3%")) == 3
    assert n(cb.Variant(size="3%", entry="first only")) == 1
    assert n(cb.Variant(size="3%", entry="edge step")) == 2          # 1.5c is < 1c above 1.0c; 2.1c is >= 1c above


def test_market_and_direction_and_book_caps():
    ms = ["R1", "R2", "R3", "D1"]
    marks = {(m, CAL[0]): 0.10 for m in ms}
    settle = {m: (CAL[9], 1.0) for m in ms}
    side = {"R1": "Reach", "R2": "Reach", "R3": "Reach", "D1": "Dip"}
    ent = {CAL[0]: [(m, 0.91, 0.02, 0.09) for m in ms]}
    # 7% each: market cap 5% clips each bet to $500
    r = run(ent, marks, settle, side, cb.Variant(size="7%", market_cap=0.05)).iloc[0]
    assert r.placed == pytest.approx(4 * 500) and r.capped
    # coin-direction 10%: three reach bets share $1,000 pro rata, the dip bet keeps $700
    r = run(ent, marks, settle, side, cb.Variant(size="7%", dir_cap=0.10)).iloc[0]
    assert r.placed == pytest.approx(1000 + 700)
    # book 20%: $2,800 wanted, cut to $2,000
    r = run(ent, marks, settle, side, cb.Variant(size="7%", book_cap=0.20)).iloc[0]
    assert r.placed == pytest.approx(2000) and r.wanted == pytest.approx(2800)


def test_cap_counts_existing_exposure():
    marks = {("A", d): 0.10 for d in CAL}
    settle = {"A": (CAL[9], 1.0)}
    side = {"A": "Reach"}
    ent = {d: [("A", 0.91, 0.02, 0.09)] for d in CAL[:5]}
    out = run(ent, marks, settle, side, cb.Variant(size="3%", market_cap=0.10))
    assert out.open_cost.iloc[-1] < 0.10 * 10000 + 1e-6                    # never more than ~10% put into one market
    assert (out.placed > 10).sum() == 4                                      # 3%, 3%, 3%, then the last ~1% of room


def test_quarter_kelly_target():
    marks = {("A", d): 0.10 for d in CAL}
    settle = {"A": (CAL[9], 1.0)}
    side = {"A": "Reach"}
    edge, net = 0.02, 0.09                                                   # full Kelly = edge / net = 22.2%
    ent = {CAL[0]: [("A", 1 - net, edge, net)], CAL[1]: [("A", 1 - net, edge, net)]}
    out = run(ent, marks, settle, side, cb.Variant(size="Kelly/4"))
    assert out.placed.iloc[0] == pytest.approx(0.25 * edge / net * 10000)
    assert out.placed.iloc[1] == pytest.approx(0.0, abs=60)                  # already at target: only tops up the drift

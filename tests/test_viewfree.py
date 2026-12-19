"""View-free rule backtest: rule masks, the ask-smile slice, and the $10,000 account simulation."""
import math
from datetime import date, timedelta
import numpy as np
import pandas as pd
import pytest
import viewfree_bt as vf
from touchlib import touch_lv, fee


def frame(rows):
    df = pd.DataFrame(rows, columns=["net", "q_lv", "q_hi", "wick"])
    df["edge"] = df.net - df.q_lv
    return df


def test_rule_masks():
    x = frame([(0.105, 0.100, 0.103, 0.004),     # edge 0.5c: passes R1, R2, R3a, R3b, R5; not R3c, R4a (needs 1c)
               (0.100, 0.100, 0.100, 0.000),     # edge 0: fails the strict market hurdle
               (0.030, 0.010, 0.012, 0.001),     # edge 2c = 200% of fair: passes everything
               (0.050, 0.040, 0.060, 0.020)])    # edge 1c, but below the ask-smile fair and the wick allowance
    m = {rid: fn(x) for rid, (_, fn) in vf.RULES.items()}
    assert m["R0"].tolist() == [True, True, True, True]
    assert m["R1"].tolist() == [True, False, True, True]
    assert m["R2"].tolist() == [True, False, True, False]
    assert m["R3a"].tolist() == [True, False, True, True]
    assert m["R3b"].tolist() == [True, False, True, True]
    assert m["R3c"].tolist() == [False, False, True, True]
    assert m["R3d"].tolist() == [False, False, True, False]
    assert m["R4a"].tolist() == [False, False, True, True]     # 0.5c < 10% of 10c; 1c >= 10% of 4c
    assert m["R4c"].tolist() == [False, False, True, False]    # 1c < 50% of 4c
    assert m["R5"].tolist() == [True, False, True, False]
    # every stricter rule is a subset of the market hurdle
    for rid in ("R2", "R3a", "R3b", "R3c", "R3d", "R4a", "R4b", "R4c", "R5"):
        assert not (m[rid] & ~m["R1"]).any(), rid


def test_ask_slice_raises_touch_value():
    T, S0 = 20 / 365, 100.0
    p = np.array([0.6 ** 2 * T * 0.9, 0.02, -0.3, 0.0, 0.1])       # a mildly skewed SVI slice
    for B, up in ((115.0, True), (88.0, False)):
        q0 = touch_lv(p, T, S0, B, up)
        assert touch_lv(vf.scaled_slice(p, 0.0), T, S0, B, up) == pytest.approx(q0, abs=1e-12)
        q1 = touch_lv(vf.scaled_slice(p, 0.015), T, S0, B, up)
        assert q1 > q0 and q1 - q0 < 0.02                          # ~1 vol point more: higher, by well under 2c
        q, d = vf.touch_value_delta(p, T, S0, B, up)
        assert q == pytest.approx(q0, abs=1e-12)
        assert (d > 0) == up                                       # reach gains when spot rises, dip loses


def test_simulate_account():
    d0 = date(2025, 1, 1); cal = [d0 + timedelta(days=i) for i in range(10)]
    # market A: untouched, settles day 5 at $1; market B: touched, worth 0 from day 3
    marks = {("A", cal[i]): 0.10 for i in range(5)} | {("B", cal[i]): 0.20 for i in range(3)}
    settle = {"A": (cal[5], 1.0), "B": (cal[3], 0.0)}
    entries = {cal[0]: [("A", 0.91), ("B", 0.81)]}
    out = vf.simulate(entries, marks, settle, cal, start_cash=10000.0, stake_pct=0.01)
    shA, shB = 100 / 0.91, 100 / 0.81
    assert out.value.iloc[0] == pytest.approx(9800 + shA * 0.9 + shB * 0.8)
    assert out.value.iloc[3] == pytest.approx(9800 + shA * 0.9)            # B touched: written off
    assert out.value.iloc[-1] == pytest.approx(9800 + shA)                  # A paid $1 per NO share
    assert not out.capped.any()


def test_simulate_no_leverage_cap():
    d0 = date(2025, 1, 1); cal = [d0, d0 + timedelta(days=1)]
    entries = {d0: [(f"M{i}", 0.5) for i in range(150)]}                    # 150 x 1% > cash: scaled to cash
    marks = {(f"M{i}", d0): 0.5 for i in range(150)}
    settle = {f"M{i}": (cal[1], 1.0) for i in range(150)}
    out = vf.simulate(entries, marks, settle, cal, start_cash=1000.0, stake_pct=0.01)
    assert bool(out.capped.iloc[0]) and abs(out.cash.iloc[0]) < 1e-9
    assert out.value.iloc[1] == pytest.approx(2000.0)                     # every NO bought at 50c paid $1


def test_fee_and_net_match_step4():
    px = np.array([0.05, 0.5, 0.95])
    assert np.allclose(fee(px), 0.01 * px * (1 - px))

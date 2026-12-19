"""Live book at larger stakes: the account simulation matches trend_bt's, the cash cap, loss clusters, stress columns."""
from datetime import date, timedelta
import numpy as np
import pandas as pd
import pytest
import stakes_bt as sb
import trend_bt as tb

D0 = date(2025, 1, 1)
CAL = [D0 + timedelta(days=i) for i in range(10)]


def test_matches_trend_bt_at_any_stake():
    marks = {("A", CAL[i]): 0.10 for i in range(5)} | {("B", CAL[i]): 0.20 for i in range(3)}
    settle = {"A": (CAL[5], 1.0), "B": (CAL[3], 0.0)}
    ent = {CAL[0]: [("A", 0.91), ("B", 0.81)], CAL[1]: [("A", 0.91)]}
    side = {"A": "Reach", "B": "Dip"}
    for pct in (0.01, 0.07, 0.40):
        a = sb.simulate(ent, marks, settle, side, CAL, start_cash=10000.0, stake_pct=pct)
        b = tb.simulate_legs({d: [(m, "NO", c) for m, c in v] for d, v in ent.items()}, marks, settle, CAL,
                             start_cash=10000.0, stake_pct=pct)
        assert np.allclose(a.value, b.value) and np.allclose(a.cash, b.cash)
        assert (a.capped == b.capped).all()


def test_cash_cap_and_losses():
    # 7% stakes on 20 markets in one day want 140% of the account: scaled down to the cash, never negative
    ms = [f"M{i}" for i in range(20)]
    marks = {(m, CAL[0]): 0.10 for m in ms}
    settle = {m: (CAL[3], 0.0 if i < 2 else 1.0) for i, m in enumerate(ms)}       # two touched
    side = {m: "Dip" for m in ms}
    out = sb.simulate({CAL[0]: [(m, 0.91) for m in ms]}, marks, settle, side, CAL, start_cash=10000.0, stake_pct=0.07)
    r0 = out.iloc[0]
    assert r0.capped and r0.wanted == pytest.approx(14000.0) and r0.placed == pytest.approx(10000.0)
    assert r0.cash == pytest.approx(0.0) and (out.cash >= -1e-9).all()
    r3 = out.iloc[3]
    assert r3.lost_n == 2 and r3.won_n == 18 and r3.lost_cost == pytest.approx(1000.0)      # 2 x $500
    assert r3.value == pytest.approx(18 * 500 / 0.91)
    assert out.open_cost.iloc[0] == pytest.approx(10000.0) and out.open_cost.iloc[3] == pytest.approx(0.0)


def test_shock_columns():
    marks = {(m, CAL[0]): 0.05 for m in "RSDE"}
    settle = {m: (CAL[5], 1.0) for m in "RSDE"}
    side = {"R": "Reach", "S": "Reach", "D": "Dip", "E": "Dip"}
    barrier = {"R": 108.0, "S": 125.0, "D": 85.0, "E": 92.0}                   # spot 100
    out = sb.simulate({CAL[0]: [(m, 0.96) for m in "RSDE"]}, marks, settle, side, CAL, start_cash=10000.0,
                      stake_pct=0.01, barrier=barrier, spot={CAL[0]: 100.0})
    one = 100 / 0.96 * 0.95                                                    # one position, marked at 1 - 0.05
    r = out.iloc[0]
    assert r.shock_up10 == pytest.approx(one) and r.shock_up20 == pytest.approx(one)      # only R (108) within +20%
    assert r.shock_dn10 == pytest.approx(one) and r.shock_dn20 == pytest.approx(2 * one)  # E (92) within -10%, D too at -20%
    assert r.max_market == pytest.approx(one)


def test_first_only_sizing():
    lb = pd.DataFrame(dict(market_id=["A", "B", "A", "A"], date=["2025-01-01", "2025-01-01", "2025-01-02", "2025-01-03"]))
    assert sb.sized(lb, "first only").date.tolist() == ["2025-01-01", "2025-01-01"]
    assert len(sb.sized(lb, "every day")) == 4

"""Stressed-definition backtest: signal helpers, variant masks, the bootstrap and the decision rule's tie-break."""
import numpy as np
import pandas as pd
import pytest
import stress_defs_bt as sd


def test_iv_percentile_trailing_window():
    iv = np.arange(1.0, 101.0)                                  # rising: today is always the maximum
    p = sd.iv_percentile(iv, win=90, min_obs=60)
    assert np.isnan(p[:59]).all() and p[59] == pytest.approx(100.0)
    assert p[-1] == pytest.approx(100.0)
    iv2 = np.r_[np.full(80, 50.0), 10.0]                        # a fall to the bottom of the range
    assert sd.iv_percentile(iv2, win=90, min_obs=60)[-1] == pytest.approx(100 / 81)
    iv3 = np.r_[np.full(70, 50.0), np.nan]                      # missing today: no signal
    assert np.isnan(sd.iv_percentile(iv3)[-1])


def test_variant_masks():
    x = pd.DataFrame(dict(H=[1, 0, 0, 0, 1, 0], R=[0, 1, 0, 0, 0, 0], T=[0, 0, 1, 1, 1, 0],
                          V=[0, 0, 1, 0, 1, 0], M=[0, 1, 0, 0, 0, 0])).astype(bool)
    x["slope"] = 0.0; x["iv_pct90"] = 0.0; x["iv_pct180"] = 0.0; x["maxz7"] = 0.0; x["maxz14"] = 0.0
    m = {k: fn(x).tolist() for k, (_, fn, _) in sd.VARIANTS.items()}
    assert m["CUR"] == [True, True, False, False, True, False]
    assert m["CUR&T"] == [False, False, False, False, True, False]
    assert m["CUR|V"] == [True, True, True, False, True, False]
    assert m["VOTE2"] == [False, False, True, False, True, False]         # H, T, V, M: row 2 has T+V, row 4 has H+T+V
    assert m["MKT2"] == [False, False, True, False, True, False]
    assert m["MKT1"] == [False, True, True, True, True, False]
    assert all(m["ALL"])
    for k in ("CUR&T", "CUR&V"):                                          # tightening is a subset of today's rule
        assert not (np.array(m[k]) & ~np.array(m["CUR"])).any()


def test_sharpe_and_bootstrap_identity():
    rng = np.random.default_rng(1)
    v = 10000 * np.cumprod(1 + rng.normal(0.0005, 0.005, 400))
    dates = pd.date_range("2025-01-01", periods=400)
    cv = pd.concat([pd.DataFrame(dict(coin="All coins", variant=k, date=dates, value=v)) for k in ("CUR", "X")])
    sd.ALL_V.setdefault("X", ("test", None))
    b = sd.bootstrap_vs_cur(cv, ids=["X"], n=200)
    assert b.sharpe_diff.iloc[0] == pytest.approx(0.0) and b.share_better_pct.iloc[0] == 0.0
    dr = np.diff(v) / v[:-1]
    assert sd.sharpe(dr) == pytest.approx(dr.mean() / dr.std(ddof=1) * np.sqrt(365))


def test_signals_reproduce_stored_regime():
    sig = sd.build_signals("BTC")                     # asserts internally that H or R equals the stored Stressed regime
    c = sig[sig.complete]
    assert len(c) > 700 and ((c.H | c.R) == (c.regime == "Stressed")).all()
    assert (c.date.min() >= sd.FIRST_DAY) and c.ts_smile_date.notna().all()
    assert (c.ts_smile_date <= c.date).all()           # never a later day's smile

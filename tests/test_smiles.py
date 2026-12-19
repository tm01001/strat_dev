"""Smile builder: forward inversion, SVI recovery from synthetic trades, interpolation in maturity."""
import math
from datetime import datetime, timezone, timedelta
import numpy as np
import pytest
from lv_touch import svi, fit_svi
import smiles as sm

T0 = datetime(2025, 3, 3, 8, tzinfo=timezone.utc)
YEAR = 365 * 86400


def code(dt):
    return f"{dt.day}{['JAN','FEB','MAR','APR','MAY','JUN','JUL','AUG','SEP','OCT','NOV','DEC'][dt.month - 1]}{dt.year % 100:02d}"


def synthetic_trades(F, S, exp, p, unit, prefix, strikes, rng, noise=0.0):
    T = (exp - T0).total_seconds() / YEAR
    out = []
    for i, K in enumerate(strikes):
        k = math.log(K / F); iv = math.sqrt(svi(k, p)[0] / T)
        for cp in ("C", "P"):
            for j in range(3):
                ivn = iv + rng.normal(0, noise)
                px = float(sm.black_unit(np.array(K / F), ivn * math.sqrt(T), cp == "C"))
                price = px if unit == "coin" else px * F
                out.append(dict(instrument_name=f"{prefix}{code(exp)}-{K:g}-{cp}".replace(".", "d"), timestamp=int(T0.timestamp() * 1000),
                                price=price, amount=1.0 + j, iv=ivn * 100, index_price=S))
    return out


@pytest.mark.parametrize("unit,prefix,S", [("coin", "BTC-", 90000.0), ("usd", "SOL_USDC-", 150.0)])
def test_forward_inversion_and_svi_recovery(unit, prefix, S):
    rng = np.random.default_rng(0)
    exp = T0 + timedelta(days=24); T = 24 / 365
    F = S * 1.006
    p_true = np.array([0.6 ** 2 * T * 0.9, 0.08, -0.25, 0.02, 0.12])
    strikes = S * np.exp(np.linspace(-0.3, 0.3, 13))
    strikes = np.round(strikes, 0 if S > 1000 else 1)
    tr = synthetic_trades(F, S, exp, p_true, unit, prefix, strikes, rng)
    pts, fwd = sm.strike_points(tr, int(T0.timestamp() * 1000), unit)
    (Fh, src, Th, Sh), = fwd.values()
    assert src == "implied" and Fh == pytest.approx(F, rel=2e-4)
    rows = sm.fit_day(pts)
    assert len(rows) == 1 and rows[0]["fit"] == "full" and rows[0]["rmse_pts"] < 0.1
    s = sm.Surface(rows)
    for k in (-0.2, 0.0, 0.2):
        assert math.sqrt(s.w(np.array([k]), T)[0][0] / T) == pytest.approx(math.sqrt(svi(k, p_true)[0] / T), abs=0.003)


def test_deep_itm_and_outliers_dropped():
    rng = np.random.default_rng(1)
    exp = T0 + timedelta(days=30); S = 3000.0; F = S
    p = np.array([0.7 ** 2 * 30 / 365, 0.05, -0.1, 0.0, 0.15])
    tr = synthetic_trades(F, S, exp, p, "coin", "ETH-", np.arange(2000, 4100, 100), rng)
    bad = dict(tr[0]); bad["iv"] = tr[0]["iv"] + 40; tr += [bad, bad, bad]           # wild prints at one strike (minority)
    pts, _ = sm.strike_points(tr, int(T0.timestamp() * 1000), "coin")
    assert pts.K.min() >= 2000
    # deep ITM calls (K << F) must not appear as call-only strikes with |delta| > 0.8: the 2000 strike survives via its put
    k2000 = pts[pts.K == 2000]
    assert len(k2000) == 1 and abs(k2000.iv.iloc[0] - math.sqrt(sm.svi(math.log(2000 / F), p)[0] / (30 / 365))) < 0.01


def test_surface_interpolation_and_extrapolation():
    T1, T2 = 7 / 365, 35 / 365
    p1 = np.array([0.04 ** 2, 0.02, -0.2, 0.0, 0.1]); p1[0] = 0.6 ** 2 * T1
    p2 = np.array([0.55 ** 2 * T2, 0.06, -0.2, 0.0, 0.2])
    rows = [dict(T=T, a=p[0], b=p[1], rho=p[2], m=p[3], sig=p[4], fit="full", rmse_pts=0.5) for T, p in ((T1, p1), (T2, p2))]
    s = sm.Surface(rows)
    k = np.array([-0.1, 0.0, 0.1])
    w_mid, how = s.w(k, 21 / 365)
    assert how == "interpolated"
    w1 = np.maximum(svi(k, p1)[0], 0); w2 = np.maximum(np.maximum(svi(k, p2)[0], 0), w1)
    assert np.allclose(w_mid, 0.5 * w1 + 0.5 * w2)
    assert s.w(k, 3 / 365)[1] == "extrapolated-short" and s.w(k, 90 / 365)[1] == "extrapolated-long"
    p, how, refit = s.slice_params(21 / 365)
    assert how == "interpolated" and refit < 0.3
    p, how, refit = s.slice_params(3 / 365)
    assert how == "extrapolated-short" and np.isclose(math.sqrt(svi(0.0, p)[0] / (3 / 365)), math.sqrt(svi(0.0, p1)[0] / T1))


def test_ls_fit_matches_lv_touch_fit():
    import json, os
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    s = json.load(open(os.path.join(root, "data", "snapshot_eth_20261218_1934.json")))
    T = 13.52 / 365; F = s["forward"]
    K = np.array([r[0] for r in s["deribit_otm"]]); iv = np.array([r[2] for r in s["deribit_otm"]]) / 100
    k = np.log(K / F); w = iv ** 2 * T
    p_nm = fit_svi(k, w); p_ls, obj = sm.fit_svi_ls(k, w)
    assert obj <= sm.svi_objective(p_nm, k, w, np.ones_like(k)) * 1.01

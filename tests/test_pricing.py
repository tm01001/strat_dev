"""Local-vol PDE checks: vanilla repricing (< 0.5 vol pts) and flat-vol touch vs reflection formula (< 0.1c)."""
import json, math, os
from datetime import datetime
import numpy as np
import pytest
from lv_touch import fit_svi, svi, european_pde, implied_vol, touch_pde, value_at, ot_flat
import touchlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_smile(name):
    s = json.load(open(os.path.join(ROOT, "data", name)))
    asof = datetime.fromisoformat(s["asof_utc"].replace("Z", "+00:00"))
    Texp = (datetime.fromisoformat(s["deribit_expiry_utc"].replace("Z", "+00:00")) - asof).total_seconds() / (365 * 86400)
    F = float(s["forward"])
    K = np.array([r[0] for r in s["deribit_otm"]], float); mark = np.array([r[2] for r in s["deribit_otm"]]) / 100
    cps = [r[1] for r in s["deribit_otm"]]
    return F, Texp, K, mark, cps


@pytest.mark.parametrize("snap", ["snapshot_eth_20261218_1934.json", "snapshot_sol_20261218_1934.json", "snapshot_20261218_1403.json"])
def test_local_vol_pde_reprices_vanillas(snap):
    F, Texp, K, mark, cps = load_smile(snap)
    p = fit_svi(np.log(K / F), mark ** 2 * Texp)
    errs = []
    for Kx, cp in zip(K, cps):
        pr = european_pde(Kx / F, cp, p, Texp) * F
        iv = implied_vol(pr, F, Kx, Texp, cp)
        target = math.sqrt(svi(math.log(Kx / F), p)[0] / Texp)
        assert iv is not None
        errs.append((iv - target) * 100)
    assert max(abs(e) for e in errs) < 0.5, errs


@pytest.mark.parametrize("sig", [0.4, 0.8])
@pytest.mark.parametrize("days", [1, 7, 21, 31, 180])
@pytest.mark.parametrize("settings", ["lv_touch default", "backtest"])
def test_flat_vol_pde_touch_matches_reflection(sig, days, settings):
    T = days / 365
    p = np.array([sig * sig * T, 0.0, 0.0, 0.0, 0.1])            # b = 0: flat total variance, local vol = sig
    for m in (1.02, 1.10, 1.15, 1.30, 0.98, 0.90, 0.85, 0.70):
        up = m > 1
        if settings == "backtest":
            q = touchlib.touch_lv(p, T, 1.0, m, up)
        else:
            x, V, _ = touch_pde(math.log(m), up, p, T, T)
            q = value_at(x, V, 0.0)
        assert abs(q - ot_flat(1.0, m, sig, T, up)) < 0.001, (m, q)


def test_touch_lv_edge_cases():
    p = np.array([0.6 ** 2 * 0.05, 0.0, 0.0, 0.0, 0.1])
    assert touchlib.touch_lv(p, 0.05, 100.0, 99.0, True) == 1.0      # already above an up barrier
    assert touchlib.touch_lv(p, 0.05, 100.0, 400.0, True) == 0.0     # |ln B/S| > 1.2
    assert touchlib.touch_flat(100.0, 110.0, 0.6, 0.05, True) == pytest.approx(ot_flat(100.0, 110.0, 0.6, 0.05, True))

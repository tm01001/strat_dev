"""End-to-end smoke test of the Step 3 machinery on synthetic data (flat 60% vol world, GBM minutes)."""
import math
from datetime import date, datetime, timedelta, timezone
import numpy as np
import pandas as pd
import regime_core as rc
import backtest_v2 as bt
import touchlib as tl


def test_pipeline_on_synthetic_world():
    rng = np.random.default_rng(3)
    start, end = date(2025, 1, 1), date(2025, 9, 30)
    t_first = tl.to_ms(tl.t0_utc(start - timedelta(days=200)))
    n = (end - start).days + 240
    sig = 0.6; dt = 1 / (365 * 1440)
    steps = n * 1440
    lr = rng.normal(-0.5 * sig * sig * dt, sig * math.sqrt(dt), steps)
    px = 50000 * np.exp(np.cumsum(lr))
    ts = t_first + np.arange(steps, dtype=np.int64) * 60000
    mins = pd.DataFrame(dict(ts=ts, open=px, high=px * 1.0002, low=px * 0.9998, close=px))
    m = tl.Minutes(mins)
    bars = tl.bars_from_minutes(m, start - timedelta(days=199), end + timedelta(days=30))
    implied = {datetime.fromtimestamp(t / 1000, tz=timezone.utc).date(): 60.0 + rng.normal(0, 3) for t in bars.ts}
    f = rc.features(bars.ts.to_numpy(np.int64), bars.high.to_numpy(), bars.low.to_numpy(), bars.close.to_numpy(), implied)
    smile_rows = []
    for i in range((end - start).days + 1):
        d = (start + timedelta(days=i)).isoformat()
        for Td in (7, 30, 90):
            T = Td / 365
            smile_rows.append(dict(date=d, window="06-10", expiry=0, T=T, F=1.0, S=1.0, a=sig * sig * T, b=1e-6, rho=0.0, m=0.0, sig=0.1,
                                   fit="full", rmse_pts=0.5, day_quality="good"))
    sdf = pd.DataFrame(smile_rows)
    specs, skipped = bt.trade_specs("BTC", sdf, m, f, start, end)
    assert len(specs) > 150
    rows = [r for s in specs[::5] for r in bt.price_spec(s)]
    df = pd.DataFrame(rows)
    # flat smile: local-vol price equals the reflection price at the smile ATM vol
    assert (df.q_lv - df.q_atm).abs().max() < 0.002
    tabs = bt.summaries(df)
    assert {"by_regime", "by_level_pct", "by_distance_round", "by_dte"} <= set(tabs)
    allrow = tabs["by_regime"]
    assert (allrow.regime == "All").any() and allrow.ess.notna().any()

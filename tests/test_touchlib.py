"""Windows, levels, Binance settlement, clustered effective sample size, Binance CSV parsing, Polymarket parsing."""
import io, math, zipfile
from datetime import date, datetime, timezone
import numpy as np
import pandas as pd
import pytest
import touchlib as tl
from backtest_v2 import cluster_stats
from data_sources import binance, polymarket as pm


def test_month_end_et_handles_dst():
    assert tl.month_end_et(date(2026, 12, 5)) == datetime(2027, 1, 1, 4, 59, 59, tzinfo=timezone.utc)   # EST
    assert tl.month_end_et(date(2026, 6, 30)) == datetime(2026, 7, 1, 3, 59, 59, tzinfo=timezone.utc)   # EDT
    assert tl.month_end_et(date(2024, 2, 1)) == datetime(2024, 3, 1, 4, 59, 59, tzinfo=timezone.utc)    # leap year


def test_round_levels():
    lv = tl.round_levels("BTC", 95000)
    assert [b for _, b, _ in lv] == [70000, 75000, 80000, 85000, 90000, 100000, 105000, 110000, 115000, 120000]
    assert all(up == (b > 95000) for _, b, up in lv)
    assert tl.round_step("BTC", 44000) == 2500 and tl.round_step("ETH", 1500) == 100 and tl.round_step("SOL", 140) == 10


def test_minutes_extremes_and_first_touch():
    ts = np.arange(0, 600) * 60000 + 1_700_000_000_000
    df = pd.DataFrame(dict(ts=ts, open=100.0, high=100.5, low=99.5, close=100.0))
    df.loc[300, "high"] = 111.0
    m = tl.Minutes(df)
    hi, lo, cov = m.extremes(ts[0], ts[-1])
    assert hi == 111.0 and lo == 99.5 and cov == 1.0
    assert m.first_touch(ts[0], ts[-1], 110.0, True) == ts[300]
    assert m.first_touch(ts[301], ts[-1], 110.0, True) is None
    assert m.price_at(ts[10]) == 100.0


def test_cluster_ess():
    rng = np.random.default_rng(0)
    x = rng.normal(size=4000); c = np.repeat(np.arange(400), 10)
    assert cluster_stats(x, c)["ess"] == pytest.approx(4000, rel=0.15)              # independent draws
    y = np.repeat(rng.normal(size=400), 10)
    assert cluster_stats(y, c)["ess"] == pytest.approx(400, rel=0.15)               # perfectly correlated within month
    few = cluster_stats(x[:40], c[:40])                                             # 4 clusters: mean only
    assert few["clusters"] == 4 and few["se"] is None and few["t"] is None and few["ess"] is None
    assert few["mean"] == pytest.approx(x[:40].mean())


def test_binance_csv_ms_and_us():
    rows_ms = "1735689600000,1,2,0.5,1.5,10,1735689659999,0,0,0,0,0\n"
    rows_us = "1735689600000000,1,2,0.5,1.5,10,1735689659999999,0,0,0,0,0\n"
    for raw in (rows_ms, rows_us):
        df = binance.parse_csv(raw.encode())
        assert df.ts.iloc[0] == 1735689600000 and df.high.iloc[0] == 2.0


def test_polymarket_parsing_and_windows():
    import polymarket_bt as pb
    assert pm.parse_market(dict(question="Will Bitcoin reach $120,000 in August?")) == ("reach", 120000.0)
    assert pm.parse_market(dict(question="Will Solana dip to $90 in March?")) == ("dip", 90.0)
    assert pm.parse_market(dict(question="?", groupItemTitle="↓ 75k")) == ("dip", 75000.0)
    assert pm.resolution(dict(closed=True, outcomes='["Yes","No"]', outcomePrices='["1","0"]')) == 1
    assert pm.resolution(dict(closed=False, outcomes='["Yes","No"]', outcomePrices='["0.3","0.7"]')) is None
    ws, we = pb.event_window(dict(title="What price will Bitcoin hit in December?", endDate="2027-01-01T05:00:00Z"), "monthly")
    assert ws == datetime(2026, 12, 1, 5, tzinfo=timezone.utc) and we == datetime(2027, 1, 1, 4, 59, 59, tzinfo=timezone.utc)
    ws, we = pb.event_window(dict(title="What price will Ethereum hit in 2025?", endDate="2026-01-01T05:00:00Z",
                                  startDate="2025-01-01T00:00:00Z"), "yearly")
    assert ws == datetime(2025, 1, 1, 5, tzinfo=timezone.utc) and we.year == 2026

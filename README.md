# btc-touch-monitor

Prices Polymarket Bitcoin, Ether and Solana one-touch markets off Deribit's volatility smile, classifies the vol regime, and surfaces touches worth selling.

- `model/` — local-vol pricer (`lv_touch.py`) and regime model (`regime_model.py`)
- `data/` — saved snapshots
- `CLAUDE.md` — build plan for Claude Code

Quick start (offline, from the saved snapshot):

    pip install -r requirements.txt
    python3 model/lv_touch.py data/snapshot_20261218_1403.json out/

Live (needs internet):

    python3 model/lv_touch.py --live BTC out/btc 60     # last number: your realised-vol view, % (optional)

## ETH and SOL (added 18 Dec 2026)

    python3 model/lv_touch.py data/snapshot_eth_20261218_1934.json out/eth
    python3 model/lv_touch.py data/snapshot_sol_20261218_1934.json out/sol
    python3 model/run_alts.py        # ETH and SOL regimes, plus BTC/ETH/SOL on common days -> model/out_eth, model/out_sol

- `lv_touch.py` now takes `asset`, `price_unit` (`coin` for BTC/ETH inverse options, `usd` for SOL_USDC linear options),
  `view_vol_pct` and `wick_pct` in the snapshot, and writes `nosell.json`: the two-hurdle screen for selling touches.
  The ladder field `delta_btc_10k` is now `delta_coin_10k`.
- `regime_core.py` is `regime_model.py` as a function, so all three coins run the same rules; it also writes the
  25-delta sale test (`naked.json`). `run_alts.py` drives ETH and SOL.
- SOL has no DVOL: its implied series is an estimate, ETH DVOL x SOL/ETH 60-day realised vol.
- Wick allowances (BTC 0.2%, ETH 0.3%, SOL 0.5% of spot) are assumptions, not measured. Replace them with the Binance
  1-minute vs Deribit index wick study.
- The ETH and SOL Polymarket slugs in `fetch_live` are assumed by analogy with the Bitcoin ones; check them on first run.
- Daily bars (`eth_w3.py`, `sol_bars.py`, `eth_dvol.py`) cover 31 Dec 2025 to 18 Dec 2026 only; the data layer should
  pull longer history.

## Backtest v2 pipeline (added 19 Dec 2026)

Historical smiles from Deribit trades, month-end touches priced on the smile, Binance settlement, real Polymarket
prices. Read-only public data; every download is cached under `data/raw/` (gitignored), so reruns don't refetch.
Results: `reports/backtest_v2.md` (findings, method, caveats), CSVs and PNGs in `reports/`.

    python3 -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt
    # Step 1: Deribit option trades -> daily SVI smiles (data/smiles/<COIN>.parquet, + _points.parquet)
    for c in BTC ETH SOL; do python3 model/smiles.py fetch $c; python3 model/smiles.py fit $c; done
    # Steps 2-3: Binance 1-minute klines, Deribit perp bars + DVOL, regime backtest v2
    python3 model/backtest_v2.py BTC ETH SOL            # -> data/derived/*_touches_v2.parquet, reports/v2_*.csv
    # Step 4: Polymarket monthly/yearly ladders (Gamma) + price history (data-api), rich/cheap vs smile
    python3 model/polymarket_bt.py BTC ETH SOL          # -> data/derived/pm_*.parquet, reports/pm_*.csv
    # Step 5: charts and generated tables
    python3 model/report_v2.py                          # -> reports/fig_*.png, reports/backtest_v2_tables.md
    python3 -m pytest -q tests
    # tables only, from the saved row-level outputs (no fetching or pricing):
    python3 model/backtest_v2.py --tables-only; python3 model/polymarket_bt.py --tables-only

Hosts used (allow them in the sandbox): www.deribit.com, history.deribit.com, data.binance.vision,
gamma-api.polymarket.com, data-api.polymarket.com (Polymarket moved price history there from clob.polymarket.com).

- `data_sources/` - throttled, retrying, cached clients: `deribit.py`, `binance.py`, `polymarket.py`.
- `model/smiles.py` - per day at 08:00 UTC: trades 06-10 UTC (widened to 00-10, then 00-24 if sparse), forward implied
  from trade price + iv, deep-ITM / sub-tick / outlier filters, size-weighted strike points, SVI per expiry (lv_touch's
  objective, bounded least squares), quality flag (good / thin / unusable), total-variance interpolation in maturity.
- `model/touchlib.py` - ET month-end windows, Polymarket-style levels, Binance settlement, local-vol and flat-vol touches.
- `model/backtest_v2.py` - Step 3: touches sold daily at 08:00 UTC to the ET month end, local-vol vs flat-vol prices,
  Binance settlement, cluster-robust stats by settlement month.
- `model/polymarket_bt.py` - Step 4: Polymarket monthly / yearly / by-date ladders, YES price at 12:00 UTC (the latest
  daily time with a fresh price for every market: older histories are 12-hourly), sell at mid minus 0.5c / 1c, settle on
  the actual resolution; Polymarket mid vs smile fair.
- `model/report_v2.py` - Step 5: charts and generated tables.
- Free Deribit trade history (history.deribit.com) starts 21 Nov 2024, so smiles cover 21 Nov 2024 - 17 Dec 2026.

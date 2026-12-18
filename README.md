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

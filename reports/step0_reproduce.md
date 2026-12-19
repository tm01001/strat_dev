# Step 0: reproduction check (18 Dec 2026)

Fresh venv from requirements.txt (Python 3.13, numpy 2.5, scipy 1.18), then the three README commands:

| Command | Result | Expected |
|---|---|---|
| `python3 model/lv_touch.py data/snapshot_eth_20261218_1934.json out/eth` | calib RMSE 0.16 vol pts, ATM 65.41%, 41 markets, 2 pass both hurdles | 0.16 |
| `python3 model/lv_touch.py data/snapshot_sol_20261218_1934.json out/sol` | calib RMSE 0.12 vol pts, ATM 71.02%, 36 markets, 18 pass both hurdles | 0.12 |
| `python3 model/run_alts.py` | ETH and SOL current regime "Trending down" (17 Dec 2026); common window 2026-04-29 to 2026-12-03, 219 days | runs |

Runtimes: 38 s (ETH), 21 s (SOL), 2 s (regimes).

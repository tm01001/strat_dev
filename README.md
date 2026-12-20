# btc-touch-monitor

Prices Polymarket Bitcoin, Ether and Solana one-touch markets off Deribit's volatility smile, classifies the vol regime, and surfaces touches worth selling.

- `model/` — local-vol pricer (`lv_touch.py`), regime model (`regime_model.py`, `regime_core.py`), live monitor
  (`monitor.py`), backtests
- `site/` — the static web page (GitHub Pages), reading `site/data/*.json`
- `data/` — saved snapshots, smiles and backtest outputs
- `CLAUDE.md` — build plan for Claude Code

Live page: https://tm01001.github.io/strat_dev/ (once Pages is enabled; see "Live monitor and web page" below).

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

## Live monitor and web page (added 19 Dec 2026)

    python3 model/monitor.py                       # all coins in config/monitor.json -> site/data/*.json (~40 s on 4 CPUs)
    python3 model/monitor.py --coins BTC --out /tmp/site_data
    cd site && python3 -m http.server 8000         # then open http://localhost:8000

`model/monitor.py` runs hourly in GitHub Actions (`.github/workflows/monitor.yml`) and publishes `site/` to GitHub Pages.
Per coin it makes one Deribit option book call, finds every live Polymarket "What price will <coin> hit" ladder
(weekly, monthly, yearly, by-date) through Gamma `/public-search`, and prices ladders that share a window end together
with `lv_touch.run` on the first Deribit expiry at or after that window end. Hosts: www.deribit.com and
gamma-api.polymarket.com only (Binance's API is geo-blocked from US-hosted runners).

- Settings: `config/monitor.json`. `view_vol_pct` null means the HAR realised-vol forecast; set a number for your own
  view. Best bets follow each coin's regime. `best_bet_rules` lists the regimes with their own rule, all `market_edge`
  (YES bid − taker fee − smile local-vol fair ≥ 1c; no vol view, no wick allowance): Stressed uses it as is
  (`reports/view_free_rules.md`, id `R3c:stressed`); Trending up and down add `max_days: 14`, the window must end
  within 14 days (`reports/trend_rules.md`, id `E14:trend`). Post-shock decay and Calm keep the two hurdles, where
  `min_edge_c` is the minimum view edge. `tested_kinds`: best bets on other ladder kinds (weekly) are flagged as
  untested. The page's top panel shows each coin's regime, why, the rule in use, that rule's backtest and the $10,000
  account running exactly the live rules (`monitor.BACKTESTS` and `monitor.BOOKS` say which report table each comes from).
  `max_pde_steps` caps PDE time steps for long windows (300 steps against the uncapped 96 per day moved fair values
  by at most 0.01c on the 18 Dec snapshot).
- Resolved markets (Gamma `closed`) are dropped. Re-listed markets count from their own start date, as their rules say.
  A market whose level the Deribit perp has crossed since it started is shown as touched and not priced, unless
  Polymarket still trades it below 90c: Polymarket settles on Binance spot, so that is a near touch through the basis,
  priced and flagged, and never a best bet.
- Regime: `regime_core` rules (unchanged) on the last complete Deribit perp daily bar, with DVOL for BTC and ETH and
  the 30-day ATM vol for SOL. SOL's history is `data/smiles/SOL.parquet`, continued by `data/live/atm30_<COIN>.csv`,
  which the job appends once a day on the first run after 08:00 UTC (it matches the smiles' 08:00 snapshot).
- Outputs: `latest.json` (everything on the page, plus `changes`: new best bets and regime changes since the previous
  run, for alerts; a best bet is not re-alerted within 24 hours), `regime.json` (400 days of regime features),
  `history.json` (45 days of per-run summaries), `backtest.json` (summary of `reports/` CSVs, including
  `strategies`: the backtest of each live rule, and `live_book`: the account running them). `latest.json["regime_rules"]` maps every regime to its rule.
- The workflow reads the previous run's JSON back from the published site instead of committing it every hour, so
  main does not grow by about 300 KB an hour. It commits only `data/live/*.csv`, at most once a day; that commit also
  keeps the repository active, so GitHub does not pause the schedule after 60 quiet days.
- One-off setup: make the repository public (GitHub Pages on the Free plan needs it), set Settings → Pages → Source to
  "GitHub Actions", and merge to main (schedules run on the default branch only). `tests.yml` runs pytest on every push.

## View-free selling rules (added 19 Dec 2026)

Backtest of selling rules that use no vol forecast, on the Step 4 Polymarket panel, with a $10,000 equity curve per
rule. Plan fixed before running: `reports/view_free_rules_spec.md`. Results and recommendation:
`reports/view_free_rules.md` (all tables: `reports/view_free_rules_tables.md`).

    python3 model/deribit_spreads.py                  # Deribit quoted half-spread -> data/derived/deribit_spreads.json
    python3 model/viewfree_bt.py                      # ask-smile + delta repricing (~25 min) -> reports/vf_*.csv
    python3 model/viewfree_bt.py --tables-only        # from the saved data/derived/pm_panel_band.parquet (seconds)
    python3 model/report_vf.py                        # reports/fig_vf_*.png, reports/view_free_rules_tables.md

## Trending-regime rules (added 19 Dec 2026)

Four ideas for best bets on Trending up / Trending down days (sell only against the trend, a higher edge bar with the
trend, buy YES where the ask is below smile fair, shorter expiries only), backtested on the Polymarket panel with
$10,000 accounts, plus a five-year BTC/ETH check of their premises at flat DVOL. Plan fixed before running:
`reports/trend_rules_spec.md`. Results and recommendation: `reports/trend_rules.md` (all tables:
`reports/trend_rules_tables.md`).

    python3 model/trend_history.py                    # Part B: Deribit bars + DVOL, Binance 1h klines -> reports/trend_hist_*.csv
    python3 model/trend_bt.py                         # Part A: rules, decision rule, accounts -> reports/trend_*.csv
    python3 model/report_trend.py                     # reports/fig_trend_*.png, reports/trend_rules_tables.md

## Live rules at larger stakes (added 19 Dec 2026)

The live book (R3c in Stressed + E14 in Trending up / down) rerun at 1%, 3%, 5% and 7% of the account per bet, per
coin and all coins, with the no-leverage cash cap made explicit, near-ruin flags, loss clusters, a ±10% / ±20% shock
estimate and a 1%–30% stake sweep. Two sizings: every signal day is an entry (as in the 1% backtests; reproduces
`trend_bt`'s live book to the cent at 1%) and one entry per market. Results: `reports/stakes.md` (all tables:
`reports/stakes_tables.md`).

    python3 model/stakes_bt.py                        # seconds -> reports/stakes_*.csv
    python3 model/report_stakes.py                    # reports/fig_stakes_*.png, reports/stakes_tables.md

## Risk caps on the live rules (added 19 Dec 2026)

270 sizing variants of the live book (flat 1/3/5/7% or quarter Kelly × entry rule × caps per market, per coin and
direction, and on the coin's book), with a decision rule fixed before running (`reports/caps_spec.md`). Results and
suggestion: `reports/caps.md` (all tables: `reports/caps_tables.md`).

    python3 model/caps_bt.py                          # about 30 seconds -> reports/caps_*.csv
    python3 model/report_caps.py                      # reports/fig_caps_*.png, reports/caps_tables.md

## Paper trading book (added 19 Dec 2026)

Page: https://tm01001.github.io/strat_dev/paper/ (linked from the monitor page). Code: `model/paper.py`, settings:
`config/paper.json`, logs: `data/paper/*.csv` (committed by the monitor workflow), page: `site/paper/` reading
`site/data/paper.json`. Research only: no orders, keys or wallet.

    python3 model/monitor.py --paper-dir /tmp/paper     # a local run that writes its paper logs outside the repo
    python3 model/paper.py --rebuild                    # site/data/paper.json from the committed logs (no network)
    python3 -m pytest -q tests/test_paper.py

- Every hourly run settles held markets that Polymarket has resolved (Gamma `closed` + outcome prices 0/1; `/markets`
  needs `closed=true` to return closed markets). Once a UTC day per coin, on the first run at or after 12:00 UTC (the
  backtests' observation time), the book marks its positions at the Polymarket mid and turns each of the page's best
  bets into one signal.
- Books (independent $100,000 accounts, each a third per coin, not rebalanced, as in the backtests): `main` 3% of the
  coin's marked sub-account per signal, max 10% per market, filled against the order book; `top3` the same filled in
  full at the best bid (the backtests' assumption, to show what depth costs); `one` 1%, no cap, order book;
  `untested` 3% + 10% cap on every best bet, including Calm / Post-shock decay (two hurdles) and weekly ladders.
  The others trade only R3c (Stressed) and E14 (Trending) on monthly, yearly and by-date ladders.
- Order-book fills: Polymarket CLOB `POST /books` (read-only). YES bids are taken best first, only at prices where
  the rule still passes (bid − 1% × p(1 − p) fee − smile fair ≥ 1c, or the two hurdles), and not below Polymarket's
  5-share minimum. The unfilled rest of the stake stays in cash. If the book cannot be read, depth books fill nothing
  that day ("no order book"). Fees match Polymarket's crypto fee schedule (`feeSchedule` rate 0.01, taker only),
  recorded per signal.
- Logs are append-only and keyed (days: date + coin; signals: date + coin + market; fills: signal + book; marks:
  date + market; settlements: market). Loading drops repeated keys, `.gitattributes` merges the CSVs line by line, and
  the workflow checks out main's tip, so missed, repeated or overlapping runs cannot double-book. A day with no run
  after 12:00 UTC has no entries and shows as missed. Equity, P&L and statistics are rebuilt from the logs each run.
- Statistics as in the backtests: daily marked values, Sharpe = mean daily return × 365 / (sd × √365), risk-free 0;
  annual figures only after 30 days. Backtest references are in `config/paper.json` (3% + 10% cap: +37.4% a year,
  Sharpe 1.48, max drawdown −13.9%; 1%: +18.4%, 1.70, −6.8%; Nov 2024 - Nov 2026, fills at mid − 1c in any size).
- Alerts: `latest.json["changes"]` now carries a `text` line per change (new best bet, regime change, paper fill of
  the `alert_book`, paper settlement) for the Telegram step.

### GitHub Actions minutes (measured 19 Dec 2026)

Before: the monitor job took 2:08-3:55 per run plus a 10-second deploy job, billed 4-5 minutes a run (each job is
rounded up to a minute); hourly would be ~3,000-3,600 minutes a month. GitHub actually started the hourly schedule only
about every three hours that day. Now: one job, coins priced in parallel processes, and the PDE and SVI fit do less
repeated work (identical prices on all three saved snapshots): the monitor step took 36 s locally on 4 CPUs (was
~160 s), so a run should bill about 2 minutes, ~1,450 a month at a true hourly cadence. Tests run once per push to a
pull request instead of twice. The step summary of each run logs the monitor's time.

## Stressed-regime definitions (added 19 Dec 2026)

Tests alternative definitions of the Stressed regime (inverted Deribit term structure, implied vol high in its
90-day range, a recent large move, and combinations with HAR) against today's (HAR above implied or RV7/RV30 > 1.3),
all with the R3c selling rule. Plan fixed before running: `reports/stress_defs_spec.md`. Results:
`reports/stress_defs.md` (all tables: `reports/stress_defs_tables.md`). Needs `data/derived/pm_panel_band.parquet`.

    python3 model/stress_defs_bt.py --overlap-only    # signals + overlap tables only (no P&L) -> reports/sd_overlap_*.csv
    python3 model/stress_defs_bt.py                   # every definition, $10,000 accounts, bootstrap -> reports/sd_*.csv (~10 s)
    python3 model/report_sd.py                        # reports/fig_sd_*.png, reports/stress_defs_tables.md

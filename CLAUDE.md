# BTC touch monitor — project brief for Claude Code

## Goal
An hourly monitor that prices Polymarket's Bitcoin "reach" / "dip" one-touch markets off Deribit's option smile, flags bets worth selling (buying NO), classifies the vol regime, publishes a private web page and pushes Telegram alerts.

## What exists (starting point)
- `model/lv_touch.py` — SVI fit (no-butterfly penalty) of Deribit's 1 Jan smile, Dupire local vol, Crank–Nicolson one-touch pricer, greeks, bid/ask-smile band, ranking of both sides of every market, cross-ladder arbs. Has `--live` mode (Deribit + Polymarket Gamma); written without network access, so test it first.
- `model/regime_model.py` + `model/deribit_daily_raw.py` — regime rules on Deribit daily bars and DVOL; data was hand-transcribed, so replace it with direct API pulls.
- `data/snapshot_20261218_1403.json` — the snapshot the model was validated on (vanilla repricing RMSE 0.37 vol pts; PDE matched Monte Carlo within 0.1¢).

## Build order
1. Repo hygiene: package layout, `requirements.txt`, pytest. Tests: SVI repricing error < 1 vol pt; PDE vs Monte Carlo within 0.2¢ on 3 barriers; reflection formula vs PDE at flat vol.
2. Data layer (`data_sources/`): Deribit public REST (option chain for the expiry nearest the Polymarket window end, `get_tradingview_chart_data`, `get_volatility_index_data`); Polymarket Gamma events by slug (monthly, weekly and yearly "What price will Bitcoin hit" ladders); Binance BTCUSDT 1-minute klines (API for recent, data.binance.vision monthly zips for history). Throttle Deribit calls; store raw pulls as dated Parquet.
3. Generalise expiry handling: pick the Deribit expiry after each ladder's window end; interpolate total variance in time when needed; support weekly ladders.
4. Strike selection: two hurdles — bid ≥ local-vol fair (market hurdle) and bid − q_view − taker fee − wick allowance > 0 (view hurdle, q_view = surface scaled to the user's vol view, skew kept). Rank by edge per capital per day; flag fragility (edge at view ±10 vols).
5. Regime job: daily, from Deribit bars + DVOL; later add Binance-based Parkinson vol and a wick study (Binance 1-min highs/lows vs Deribit index).
6. Backtest: Polymarket historical prices (on-chain fills or CLOB price history) vs realised touches on Binance 1-min data, by regime.
7. Scheduling: GitHub Actions cron (hourly pricing, daily regime) committing JSON to `site/data/`.
8. Front end: static page in `site/` (GitHub Pages, private repo) reading the JSON: best bets, two-hurdle table, ladder vs fair, regime panel, heatmaps.
9. Alerts: Telegram bot message when a strike passes both hurdles or the regime changes. Bot token in GitHub Actions secrets, never in the repo.

## Conventions
- Label figures as reported (source, time), derived, or estimate. No secrets in code. Read-only market data only; no order placement.

## Added 18 Dec 2026: ETH and SOL
Same pipeline for ETH (inverse options, DVOL) and SOL (SOL_USDC linear options, no DVOL: proxy implied = ETH DVOL x SOL/ETH
60-day realised, label everything built on it as an estimate). Generalise the data layer and the site to a coin list.

## Added 19 Dec 2026: backtest v2 (historical smiles, month-end touches, real Polymarket prices)
Pipeline and rerun commands: README.md "Backtest v2 pipeline". Results: reports/backtest_v2.md.
- Data layer exists: `data_sources/` (Deribit trades/instruments/perp bars/DVOL, Binance data.binance.vision 1m klines,
  Polymarket Gamma + price history). All pulls cached under `data/raw/` (gitignored); throttled with backoff.
- Facts learned (Dec 2026): www.deribit.com returns no option trades for time-range queries; history.deribit.com serves
  them from 2024-11-21 only (longer history needs a paid source such as Tardis.dev: ask first). Trades carry no
  underlying price, so `smiles.py` implies the forward from price + iv. SOL options are under currency USDC
  (prefix SOL_USDC-). Polymarket retired CLOB /prices-history (HTTP 410); use data-api.polymarket.com/v2/prices-history.
  data-api params that work: tokenId + start/end in epoch seconds (span <= 15 days) + bucketSeconds=3600 for hourly;
  hourly data exists only for recent markets (from ~Sep 2026), older ones only via interval=max (12 h points at 00:00 and
  12:00 UTC). So the Polymarket panel is observed at 12:00 UTC: an 08:00 panel would use 8-hour-stale prices.
  Gamma slugs are irregular (e.g. `...-in-october-985`): discover via /public-search, classify by title. Ladder kinds:
  monthly, yearly, by-date ("by March 31"). Polymarket resolutions agree with Binance 1m highs/lows on every checked market.
  Binance spot files switched open_time to microseconds on 2025-01-01.
- Smile quality: `day_quality` good / thin / unusable (judged on 3-120 day expiries); backtests skip unusable days and
  report good-only results as a robustness check. Interpolated maturities are labelled (interpolated / extrapolated).
- Regime rules are unchanged (regime_core.py, BTC rules for every coin); the regime for trade day D is bar D-1's, which
  closes at D 08:00 UTC. SOL implied = 30-day ATM vol from the smiles (replaces the ETH-DVOL proxy).
- Statistics: means with standard errors clustered by settlement month (Polymarket: by event); with fewer than 5
  clusters only the mean is reported (`backtest_v2.MIN_CLUSTERS`). Treat cells under ~10 months as anecdotal.
- Rebuild tables without repricing: `backtest_v2.py --tables-only`, `polymarket_bt.py --tables-only`.
- Tests: `python3 -m pytest -q tests` (vanilla repricing < 0.5 vol pts, flat-vol PDE touch vs reflection < 0.1c, ...).

## Added 19 Dec 2026: live monitor and web page (steps 7-8)
Run and setup: README.md "Live monitor and web page". Code: `model/monitor.py`, `config/monitor.json`, `site/`
(vanilla JS + inline SVG, no build step), `.github/workflows/monitor.yml` (hourly at :23 UTC, then deploys Pages) and
`tests.yml`. The repo is public and the page is public: never commit anything private.
- The monitor uses only www.deribit.com and gamma-api.polymarket.com (Binance's API is geo-blocked on US runners).
  Touch checks use Deribit perp 1h bars from each market's start (1-minute bars for its first partial hour).
- Gamma facts: event `endDate` = window end (00:00 ET); resolved markets have `closed: true`; levels are re-listed
  mid-window with a later `startDate` and count "from the creation of this market"; weekly ladders are titled
  "December 14-20", daily ones "on December 19" (daily is left out of `kinds` in config/monitor.json by default).
- State between runs is read back from the published site; only `data/live/*.csv` is committed (daily).
- Next: Telegram alerts (step 9) from `latest.json["changes"]`, with TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID as
  Actions secrets.

## Added 19 Dec 2026: view-free selling rules (R3c live in Stressed)
Plan: reports/view_free_rules_spec.md (fixed before running). Results: reports/view_free_rules.md. Code:
`model/viewfree_bt.py`, `model/deribit_spreads.py`, `model/report_vf.py`.
- The plan's decision rule picked "bid - fee - smile fair >= 1c, Stressed regime only" (pooled +8.7c per $1, t 4.4,
  790 monthly-ladder trades). Ask-smile hurdle, wick allowance and relative-edge thresholds added nothing or hurt.
  Hurdle rules without the Stressed filter lost money in months when the coin rose.
- Deribit has no free historical order books: the ask smile is the mid smile x (1 + h), h = one day's quoted relative
  half-spread (BTC 1.5%, ETH 1.7%, SOL 1.2% of vol; estimate). Fills print 0.1-0.6% of vol from Deribit's mark.
- Live page (Tim approved 19 Dec): best bets use this rule in Stressed (`best_bet_rules` in config/monitor.json,
  `best_rule` / `apply_best_rule` in monitor.py) and E14 in Trending up / down (next section). Post-shock decay and
  Calm keep the two hurdles (never backtested). The landing panel shows each coin's regime, why, the rule in use, the
  rule's backtest and the $10k account running exactly the live rules. A new live rule needs an entry in
  `monitor.BACKTESTS` (results table + filter) and, for the account line, in `monitor.BOOKS` (keyed by the sorted
  backtest ids joined with "+"). Best bets on ladder kinds outside `tested_kinds` (weekly) are flagged as untested.

## Added 19 Dec 2026: trending-regime rules (E14 live in Trending up / down)
Plan: reports/trend_rules_spec.md (fixed before running). Results: reports/trend_rules.md. Code: `model/trend_bt.py`,
`model/trend_history.py`, `model/report_trend.py`.
- The plan's decision rule picked E14 for Trending up / down: bid - fee - smile fair >= 1c AND <= 14 days to the window
  end, both sides (+12.6c per $1, 116 monthly-ladder trades, 19 months). Live book R3c-in-Stressed + E14: Sharpe 1.70 vs
  1.47 for R3c alone. Selling only against the trend, a higher bar with the trend, and buying YES below fair did not
  qualify; buying lost money.
- Five-year check (BTC/ETH, May 2021-Nov 2026, flat DVOL, Binance 1h settlement): with- vs against-trend made no
  difference before Nov 2024; short expiries beat long ones only in the Polymarket period. `data_sources/binance.py`
  takes interval "1h" for long histories.
- Tim adopted E14 for the live page on 19 Dec (config `max_days: 14`). Weekly ladders (all <= 7 days) were not
  tested: the page shows weekly E14 picks flagged as untested.

## Added 19 Dec 2026: live rules at larger stakes
Results: reports/stakes.md. Code: `model/stakes_bt.py`, `model/report_stakes.py`. Live page unchanged.
- The 1% backtests add a stake every day a market stays a pick (3.3 days on average, up to 14), so concentration in one
  market, not the number of bets, drives the risk at higher stakes. "First only" sizing (one entry per market, as the
  paper track record would count bets) earns less per dollar: later entries in a market made 13c per $1 vs 8c for the
  first. In the all-coins account a stake % is of that coin's $3,333 sub-account (3% = $100 at the start).
- All coins, every-day sizing: $14.1k / $22.1k / $24.7k / $25.8k at 1/3/5/7%, max DD -7/-21/-32/-35%, Sharpe 1.70 /
  1.41 / 1.20 / 1.13; nothing fell below half its start. Near ruin (> 50% off peak): SOL at 5% and 7%, BTC at 7%.
  The cash cap binds on 43% of signal days at 7%; in-sample growth peaks near 6%.

## Added 19 Dec 2026: risk caps on the live rules
Plan: reports/caps_spec.md (fixed before running). Results: reports/caps.md. Code: `model/caps_bt.py`,
`model/report_caps.py`. Live page unchanged.
- At 3% per daily signal (all coins): uncapped Sharpe 1.41, DD -21%; no market above 10% of the coin's account: Sharpe
  1.48, DD -14%, +37%/yr (vs +48%). Caps per coin-direction and on the book cut the best bets (later entries on
  surviving markets) and lower Sharpe; one entry per market is worst. Quarter Kelly no better than flat 1%.
- The plan's Sharpe-first rule picked 1% uncapped for both 15% and 25% budgets: Sharpe falls with stake here, so a
  Sharpe-first rule always picks the smallest stake. Rank stakes by return within a drawdown budget instead.

## Added 19 Dec 2026: paper trading book
Run, design and minutes: README.md "Paper trading book". Code `model/paper.py`, config `config/paper.json`, logs
`data/paper/*.csv` (append-only, committed by `monitor.yml`), page `site/paper/` (own URL: /paper/).
- Tim asked (19 Dec) for $100,000 starting capital and a separate page with positions, P&L and portfolio stats. Books:
  main (3% + 10% market cap, order-book fills), top3 (same, full fill at best bid), one (1%), untested (all page picks).
- Fills walk the Polymarket CLOB order book (clob.polymarket.com `POST /books`, read-only) only at prices where the
  rule still passes: at $1,000 stakes many signals fill partly. Settlement = Polymarket resolution via Gamma.
- Never edit or rewrite `data/paper/*.csv` by hand; to restart the book, ask Tim, then archive the folder.
- Monitor runs one job; coins are priced in parallel processes (`MONITOR_WORKERS=1` for one process).

## Added 19 Dec 2026: alternative Stressed definitions (backtest only; live rules unchanged)
Plan: reports/stress_defs_spec.md (fixed before running). Results: reports/stress_defs.md. Code:
`model/stress_defs_bt.py`, `model/report_sd.py`.
- Today's Stressed = HAR forecast > implied OR RV7/RV30 > 1.3 (not HAR alone). With R3c, no alternative beat its
  all-coins Sharpe (1.47), so the plan keeps it. A recent large move is 97% inside today's rule (redundant); an
  inverted term structure (7d ATM > 30d ATM) hurt alone and combined; "today's rule or implied >= 80th pct of 90 days"
  made more money with a deeper drawdown at the same Sharpe; best HAR-free: 2 of (term structure, implied range,
  large move), Sharpe 1.24.
- Shock-based signals (RV spike, large move) were the only ones positive in up months; today's rule was flat there.

# Trending-regime rules: test plan (fixed before running)

Written 19 Dec 2026, before any of these rules were run. Committed on its own so the plan can be checked against the
results. Results will go to `reports/trend_rules.md`; code in `model/trend_bt.py` (Polymarket panel) and
`model/trend_history.py` (five-year check).

Trade counts per rule were looked at before writing this (to set the minimum-sample rule); no P&L was.

## Question

The live page will use "edge ≥ 1c, Stressed only" (R3c, Stressed; `reports/view_free_rules.md`) in Stressed regimes.
In Trending up and Trending down regimes the backtests found that hurdle rules lean towards selling reaches, and that
selling touches in the direction the coin is moving is the risk. Which rule, if any, should drive best bets in the two
trending regimes?

Regime rules are unchanged (`model/regime_core.py`): Stressed first, then Trending down (drawdown from the 30-day high
below −20%), then Trending up (rally from the 30-day low above +20%). A trending day is therefore never a Stressed day.
The trend direction is the regime's: in Trending up, reaches are **with the trend** and dips are **against** it; in
Trending down, dips are with the trend and reaches against it.

## Part A: Polymarket panel (decides)

### Data (unchanged from Step 4 and PR #2)

- `data/derived/pm_panel_band.parquet` (the Step 4 panel plus PR #2's columns): YES price at 12:00 UTC per market and
  day, treated as the mid; Binance spot at 12:00; the day's 08:00 Deribit smile and its local-vol fair value q; the
  regime of bar D−1. Days after the level was touched are already dropped. Only events whose window has fully passed
  (21 Nov 2024 to 30 Nov 2026).
- **Monthly ladders, trending days only, are the primary sample**: 3,219 market-days (BTC 475, ETH 1,322,
  SOL 1,422) in 25 settlement months; 19 months have Trending-up days and 11 have Trending-down days. BTC has only
  13 Trending-down days (3 events). Yearly and by-date ladders go to the CSVs only (anecdotal).

### Fills, fees, P&L

- Primary fill: bid = mid − 1c, ask = mid + 1c. Sensitivity: mid ± 0.5c.
- fee = 0.01 × p × (1 − p) per $1 payout at the traded price p, for sells and buys alike (the brief's taker fee; not
  verified, an assumption).
- Sell YES (buy NO): net = bid − fee(bid); edge = net − q; P&L = net − 1{resolved YES}. Rows need bid > 0.1c.
- Buy YES: cost = ask + fee(ask); buyer edge = q − cost; P&L = 1{resolved YES} − cost. Rows need ask < 99.9c.
- Settled on Polymarket's actual resolution.

### Rules (trending days only)

| id | idea | trades |
|---|---|---|
| T0 | reference | sell every market |
| T1 | baseline | sell where edge > 0 (market hurdle), both sides |
| T1c | baseline | sell where edge ≥ 1c, both sides (the Stressed rule, applied to trends) |
| A0 | 1, reference | sell every against-trend market |
| A1 | 1: sell only against the trend | sell against-trend markets where edge > 0 |
| A1c | 1 | sell against-trend markets where edge ≥ 1c |
| B2 | 2: raise the bar with the trend | sell against-trend where edge ≥ 1c, and with-trend where edge ≥ 2c |
| B3 | 2 | sell against-trend where edge ≥ 1c, and with-trend where edge ≥ 3c |
| C0 | 3, reference | buy YES on every with-trend market |
| C1 | 3: buy where the ask is below fair | buy YES on with-trend markets where buyer edge > 0 |
| C1c | 3 | buy YES on with-trend markets where buyer edge ≥ 1c |
| D1c | 3: buy as well as sell | T1c sells plus C1c buys |
| D2c | 1 + 3 | A1c sells plus C1c buys |
| E14 | 4: shorter expiries only | T1c, only with 14 days or less to the window end |
| E7 | 4 | T1c, only with 7 days or less to the window end |

Fifteen rules, of which twelve are candidates (T0, A0 and C0 are references). A market cannot be both sold and bought
on one day (that would need bid − fee ≥ q + 1c and ask + fee ≤ q − 1c).

### Statistics (as in PR #2)

- Mean P&L per trade (one market on one day, one leg), c per $1 payout. Standard errors clustered by event per coin;
  pooled across coins, clustered by settlement month (BTC, ETH and SOL events of one month share a market path).
  Fewer than 5 clusters: mean only.
- Splits: by coin; by trend direction (Trending up, Trending down); by side and leg.
- Robustness: halves of the sample (events settling Dec 2024–Nov 2025 vs Dec 2025–Nov 2026); good-smile days only;
  fills at mid ± 0.5c.

### Decision rule (fixed now)

A candidate qualifies only if all of these hold, on monthly ladders at mid ± 1c:

1. pooled mean P&L per trade above 0 with t ≥ 2.0;
2. mean P&L above 0 for at least two of the three coins;
3. pooled mean P&L above 0 in Trending up and in Trending down, each on its own;
4. at least 75 trades pooled, in at least 10 settlement months;
5. its premise holds on the five-year history (Part B, BTC and ETH pooled, all levels):
   - A1, A1c: against-trend sales at fair have mean P&L above 0;
   - B2, B3: with-trend sales at fair earn less than against-trend sales;
   - C1, C1c, D1c: with-trend sales at fair have mean P&L below 0 (so buying with the trend at fair made money);
   - D2c: both the A and the C premise;
   - E14, E7: sales with 14 (7) days or less to go earn more than all trending sales;
   - T1, T1c: no condition (their edge is Polymarket against the smile, which Part B cannot test).

Among the candidates that qualify, take the one with the **highest daily Sharpe ratio of the all-coins $10,000
trending-only account** (Tim asked for the highest-Sharpe strategy); on a tie of judgement, the simpler one.
If none qualifies, the plan's answer is **no best bets in trending regimes**, and the closest candidate is reported
as one to watch.

### $10,000 accounts (sizing as in PR #2; an assumption, not a recommendation)

- Monthly ladders, mid ± 1c. One $10,000 account per coin, and an all-coins account of three $3,333.33
  sub-accounts (not rebalanced).
- Every trade is one entry of 1% of the account's current value (cash plus open positions marked at the
  Polymarket mid: NO at 1 − mid, YES at mid). Cost per $1 payout: 1 − bid + fee for NO, ask + fee for YES.
- No leverage: a day's entries are scaled down pro rata if they cost more than the cash on hand.
- Settlement as in PR #2: an untouched market pays NO $1 at its window end; a touched market pays YES $1 (and NO 0)
  from the day after its last untouched panel row (estimate, within a day).
- Two sets of accounts:
  - **trending-only**: the rule trades on trending days only; cash idles otherwise;
  - **live book**: R3c in Stressed plus the rule in trending regimes, against R3c in Stressed alone.
- Reported: final value, return, annual return (compounded), annual volatility and Sharpe from daily changes in the
  marked value (risk-free rate 0), maximum drawdown, worst month, average share deployed, days capped.

## Part B: five years of BTC and ETH (checks the premises)

The Polymarket sample is short, falling and thin in trends. Part B asks whether the direction ideas hold over
May 2021 to Nov 2026, which includes the 2021 and 2023–24 rallies and the 2022 fall. It uses no Polymarket prices
and no smiles (Deribit's free trade history starts 21 Nov 2024), so it tests the touch outcomes against a flat-vol
price, not a strategy that could have been traded.

- Coins: BTC and ETH (SOL has no DVOL; left out).
- Regimes: `regime_core` rules unchanged, on Deribit perpetual daily bars (08:00 UTC, from May 2019) and DVOL daily
  closes (from 24 Mar 2021). The regime of bar D−1 applies to trade day D. Because HAR's rescaling and the DVOL
  percentile depend on where the history starts, this series differs from PR #1's on about 8% of overlapping days;
  Part B uses its own series throughout.
- Trade days: every day D, at 08:00 UTC, in Trending up or Trending down; all regimes are kept for context.
- Levels: Polymarket-style round levels 1% to 30% from spot (`touchlib.round_levels`), running to 23:59:59 ET on the
  last day of D's month, as in Step 3. Spot S0 = Binance spot at D 08:00.
- Price (estimate): q = zero-drift reflection formula at DVOL of bar D−1 (Step 3's `q_flat`). Sell at q, P&L =
  q − fee(q) − 1{touched}. No spread.
- Settlement: Binance spot 1-hour highs and lows from D 08:00 UTC to the window end (data.binance.vision). The window
  starts and ends on the hour, and an hour's high is the highest 1-minute high, so this matches Polymarket's
  1-minute rule.
- Splits: with vs against trend; days to the window end (≤ 7, ≤ 14, > 14); by year; before the smile history
  (May 2021–Oct 2024) vs the Polymarket period (Nov 2024–Nov 2026).
- Calibration: on the Polymarket period, Step 3's touches (same round levels, both the smile's q_lv and the flat q)
  show how far flat pricing moves the with/against split.
- Statistics: means with standard errors clustered by settlement month (BTC and ETH pooled by month).

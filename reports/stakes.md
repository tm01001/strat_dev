# The live rules at larger stakes: 1%, 3%, 5% and 7% of the account per bet

19 Dec 2026. Asked by Tim: rerun the multi-regime backtest (the live book: R3c in Stressed + E14 in Trending up /
down) at stakes of 3%, 5% and 7% of the account, and flag anything that goes bankrupt. Everything here is **derived**
from Polymarket mids at 12:00 UTC and Deribit smiles. The stress columns are **estimates**. Stake sizes are
scenarios, not recommendations. All tables: [`stakes_tables.md`](stakes_tables.md).

## Answer

- **No account went bankrupt, and none fell below half of its $10,000 start.** The lowest value any account reached
  at 3%, 5% or 7% was $6,329 (BTC at 5%, 17 Dec 2024, less than four weeks after the start).
- **The $10,000 all-coins account (the one the live page shows) never came near ruin.** Final value $14,100 at 1%,
  $22,070 at 3%, $24,710 at 5% and $25,850 at 7%. The worst drawdown grows from −7% to −21%, −32% and −35%, and the
  Sharpe ratio falls from 1.70 to 1.41, 1.20 and 1.13.
- **Three single-coin accounts are flagged as near ruin** (they lost more than half of their peak value):
  - SOL at 5% and at 7% lost 71% from the peak. Aug 2025, $23k down to $6.9k: a SOL rally touched reach levels the
    account had piled into. Still −58% and −66% with open positions held at cost, so these are real losses, not mark
    noise.
  - BTC at 7% lost 64% from the peak. Most of that peak was a paper gain on one market (BTC dip $65k, March 2026),
    which went to zero when BTC fell through $65k at the end of March. With open positions held at cost the drawdown
    is −36%.
  - BTC at 5% stopped right at the line, at −50.0%.
- **Going from 5% to 7% adds almost nothing.** No leverage is allowed, so a day's bets are cut back to the cash on
  hand. At 7% that cap bites on 43% of the days with picks and cuts 46% of the intended stake: the account is
  already fully invested whenever the rules fire. In this sample the all-coins final value peaks at about 6% per bet
  ($26,430). Past 9–10% the drawdown passes −50%, and at 25% the account ends below its start
  ([sweep](#5-stake-sweep-where-it-breaks)).
- **The risk is concentration in a few markets.** The backtest adds a new stake every day a market stays a pick
  (3.3 days on average, up to 14), so at 7% one market grew to 57–64% of a coin's account. The largest single loss:
  SOL reach $110 in Sep 2026, 60% of the SOL account at 7%, in one market.
- **The sample is a net bear market**: BTC −38%, ETH −47% and SOL −73% from Nov 2024 to Dec 2026 (reported, Binance),
  with one rally in 2025. The flagged losses came from fast moves through levels the book had piled into: rallies
  for SOL (reach levels) and a fall for BTC (dip $65k). A sustained bull market, where reach levels are touched month
  after month, is not in the data. **The drawdowns at 3–7% probably understate the real risk.**

## 1. How it was run

The rules, fills, fees, marks and settlement are those of the 1% live-book backtest in PR #2/#3
(`model/trend_bt.py`). Only the stake changes.

- **Rules**: R3c in Stressed (bid − fee − smile fair ≥ 1c) and E14 in Trending up / down (the same edge bar, and 14
  days or less to the window end). Both sell YES, which means buying NO. Monthly ladders, Nov 2024 – Nov 2026.
- **Fills**: bid = mid − 1c, fee 0.01·p·(1−p). Positions are marked at the 12:00 UTC mid. A touched market is worth 0
  from the day after its last untouched day in the data (estimate).
- **Stake = the NO cost**, the most the bet can lose, = stake% × the account's marked value that day, so it compounds
  up and down with the account. Selling YES at 10c means $100 buys about 111 NO shares: +$11 less fees if the level
  is never touched, −$100 if it is.
- **Deployment cap (the same as at 1%)**: no leverage. If a day's bets cost more than the cash on hand, every one of
  that day's stakes is scaled down pro rata. Cash never goes negative, so an account cannot go below zero; ruin means
  its value sliding towards zero.
- **Near ruin**: the account below 50% of its $10,000 start, or more than 50% lost from its peak.
- **Accounts**: one $10,000 account per coin, and an all-coins account of three $3,333 sub-accounts (one per coin,
  not rebalanced), as before.
- **Two sizings**:
  - *Every signal day is an entry*: the rule of the 1% backtests. A market that stays a pick for ten days gets ten
    stakes. At 1% this reproduces the PR #2/#3 live book to the cent ($14,098, Sharpe 1.70), checked on every run.
  - *One entry per market, on its first signal day*: closer to how the planned paper track record counts bets
    (each bet once, when it first appears).
- **Statistics**: daily changes in the marked value on calendar days. Annual return compounded over 2.03 years. Sharpe
  with risk-free rate 0. Max drawdown from the marked peak, plus "at cost" (open positions held at what they cost
  until they settle), so that a paper gain on an open market doesn't set the peak.

## 2. All-coins account

![All coins, account value and drawdown per stake](fig_stakes_equity.png)

| sizing | stake | final | annual return | volatility | Sharpe | max drawdown (at cost) | lowest value | worst month | avg deployed | cap binds (signal days) | stake cut by cap |
|---|---|---|---|---|---|---|---|---|---|---|---|
| every day | 1% | $14,100 | +18.4% | 10.3% | 1.70 | −6.8% (−5.9%) | $9,464 | Aug 2025, −2.5% | 6.7% | 0% | 0% |
| every day | **3%** | **$22,070** | +47.7% | 31.2% | 1.41 | −21.4% (−18.1%) | $8,355 | Aug 2025, −9.1% | 18.3% | 12% | 17% |
| every day | **5%** | **$24,710** | +56.1% | 46.4% | 1.20 | −31.5% (−28.3%) | $7,880 | Aug 2025, −18.9% | 24.8% | 27% | 32% |
| every day | **7%** | **$25,850** | +59.6% | 56.2% | 1.13 | −35.0% (−37.8%) | $7,657 | Aug 2025, −21.4% | 29.0% | 43% | 46% |
| first only | 1% | $10,780 | +3.8% | 4.7% | 0.82 | −4.5% (−2.7%) | $9,904 | Aug 2025, −1.7% | 2.3% | 0% | 0% |
| first only | 3% | $12,360 | +11.0% | 13.9% | 0.82 | −13.2% (−8.1%) | $9,711 | Aug 2025, −5.2% | 6.8% | 0% | 0% |
| first only | 5% | $13,810 | +17.2% | 22.9% | 0.81 | −21.5% (−13.5%) | $9,516 | Aug 2025, −9.0% | 11.1% | 1% | 0.4% |
| first only | 7% | $14,680 | +20.8% | 31.7% | 0.76 | −29.5% (−18.9%) | $9,319 | Aug 2025, −13.0% | 15.0% | 5% | 3.9% |

- Every all-coins account's lowest point was 17 Dec 2024, four weeks in, when BTC reach $105k and ETH reach $4,100
  were touched. At 7% the account was down 23% by then. Starting at a bad moment is part of the risk at these sizes.
- Volatility keeps rising with the stake (10% → 31% → 46% → 56% a year) while the annual return flattens (18% → 48%
  → 56% → 60%), because the cash cap binds more often and losses compound. That is why the Sharpe ratio falls.
- With one entry per market the edge per dollar is lower. The first entry in a market made 8c per $1 staked, later
  entries 13c. Later entries come once the market has survived untouched and is closer to its end (no future
  information is used). So counting each bet once measures a weaker strategy than the backtest. Worth knowing before
  comparing the paper track record with these numbers. *(Corrected 19 Dec: an earlier version said 10c and 23c,
  computed on the E14 entries only.)*
- In the all-coins account each bet is the stake % of **that coin's** $3,333 sub-account, as in PR #2/#3. So a 3%
  bet is $100 at the start (1% of the whole $10,000) and a 7% bet is $233. In a single-coin account a 7% bet is $700.

## 3. Per coin

![One $10,000 account per coin](fig_stakes_equity_by_coin.png)

Every signal day is an entry:

| coin | stake | final | annual return | volatility | Sharpe | max drawdown (at cost) | near ruin | lowest value | worst month | cap binds (signal days) |
|---|---|---|---|---|---|---|---|---|---|---|
| BTC | 1% | $13,350 | +15.3% | 14.7% | 1.05 | −13.6% (−7.0%) | no | $8,959 | Mar 2026, −2.1% | 0% |
| BTC | 3% | $17,690 | +32.4% | 43.0% | 0.88 | −39.6% (−21.2%) | no | $6,724 | Mar 2026, −8.8% | 22% |
| BTC | 5% | $20,590 | +42.7% | 60.6% | 0.91 | −50.0% (−25.0%) | on the line | $6,329 | Mar 2026, −16.7% | 31% |
| BTC | 7% | $21,290 | +45.1% | 75.0% | 0.91 | −63.5% (−35.8%) | **YES** | $6,637 | Mar 2026, −25.4% | 37% |
| ETH | 1% | $13,390 | +15.5% | 9.8% | 1.52 | −5.7% (−4.0%) | no | $9,432 | Jul 2025, −2.0% | 0% |
| ETH | 3% | $21,320 | +45.2% | 28.9% | 1.44 | −16.6% (−11.7%) | no | $8,342 | Jul 2025, −6.0% | 11% |
| ETH | 5% | $29,290 | +69.8% | 46.4% | 1.37 | −26.9% (−19.1%) | no | $7,310 | Jul 2025, −10.0% | 26% |
| ETH | 7% | $34,110 | +83.0% | 62.6% | 1.27 | −36.6% (−26.2%) | no | $6,335 | Jul 2025, −13.9% | 38% |
| SOL | 1% | $15,560 | +24.3% | 18.7% | 1.26 | −18.2% (−12.8%) | no | $9,999 | Aug 2025, −6.7% | 0% |
| SOL | 3% | $27,200 | +63.7% | 56.2% | 1.17 | −48.5% (−36.8%) | no (close) | $9,997 | Aug 2025, −21.3% | 13% |
| SOL | 5% | $24,250 | +54.7% | 91.1% | 0.98 | −70.6% (−58.3%) | **YES** | $6,861 | Aug 2025, −43.1% | 29% |
| SOL | 7% | $22,150 | +48.0% | 99.5% | 0.94 | −70.9% (−65.5%) | **YES** | $6,807 | Aug 2025, −50.3% | 43% |

With one entry per market, BTC at 7% is the only single-coin account flagged (−55% from the peak, −35% at cost). SOL
at 7% comes close (−46%). Full table: [`stakes_tables.md`](stakes_tables.md).

SOL shows the problem with larger stakes: at 5% and 7% it ends *below* the 3% account, because the August 2025 loss
hit an account that was fully invested.

## 4. Losses that came together, and stress

| account | stake | worst loss cluster: date, markets touched, stake lost | % of account | largest single market | peak share on reach levels | instant +20% move | instant −20% move |
|---|---|---|---|---|---|---|---|
| All coins | 1% | 19 Sep 2026, 3 markets, $532 | 3.9% | 7% | 44% | 14% | 11% |
| All coins | 3% | 19 Sep 2026, 3 markets, $2,843 | 13.3% | 25% | 76% | 38% | 33% |
| All coins | 5% | 19 Sep 2026, 3 markets, $5,457 | 22.2% | 32% | 87% | 62% | 47% |
| All coins | 7% | 19 Sep 2026, 3 markets, $8,571 | 32.2% | 34% | 92% | 69% | 52% |
| SOL | 5% | 24 Aug 2025, 1 market, $6,413 | 52.7% | 67% | 100% | 99% | 67% |
| SOL | 7% | 19 Sep 2026, 1 market, $17,470 | 60.2% | 64% | 100% | 100% | 66% |
| BTC | 7% | 16 Dec 2024, 1 market, $2,798 | 25.1% | 57% | 100% | 75% | 65% |

- **Worst cluster (all coins)**: 19 Sep 2026, when a rally touched SOL reach $110, BTC reach $80k and ETH reach
  $2,600 together. At 7% that cost 32% of the account in one day. The SOL market alone had seven stakes, taken on
  days between 8 and 18 Sep.
- **Largest single market**: the most the account ever held in one market (marked). With every-day entries this
  reaches 46–67% of a coin account at 5% and 57–64% at 7%. With one entry per market it stays at or below 42%.
- **Instant ±20% move (estimate)**: the share of the account in NO positions on levels within 20% of spot, which a
  sudden move of that size would have touched, at the worst moment in the sample. In the all-coins account all
  three coins are assumed to move together. At 7%, a 20% jump would have touched positions worth 69% of the account
  (14% at 1%). It counts only the positions touched and ignores gains elsewhere.
- **Reach-level exposure is the bigger worry** given the sample. The all-coins account at 7% at one point had 92% of
  its value on reach levels, the side a rally hits. The sample's crashes hit dip levels, but its net direction was
  down, so a long rally is the scenario it has seen least.

## 5. Stake sweep: where it breaks

![Final value and worst drawdown against the stake](fig_stakes_sweep.png)

All-coins account, in-sample, so the peak is fitted to this one path and would move on another:

- **Every signal day is an entry**: the final value rises to about $26,400 at 6%, then falls. The drawdown passes −50%
  at 10%. The account ends below $10,000 at 25% ($5,711) and at 30% ($2,148, after dropping to $1,849).
- **One entry per market**: peaks at about $15,900 at 10%, passes −50% at 12%, and is back to $10,000 at 20%.
- So 3%, 5% and 7% are all below the stake where this sample would have broken the all-coins account. The margin is
  smaller than it looks for a single coin (SOL broke at 5%) and in a market that goes up for longer.

## 6. Caveats

1. **Bear-leaning sample** (above): drawdowns at higher stakes probably understate the risk. 25 months with trades,
   2.03 years: a single bad month can change these numbers a lot.
2. **Liquidity is not modelled.** At 7% of a $25k account a single bet is about $1,750. Fills are assumed at
   mid − 1c whatever the size. Polymarket's far-from-spot levels, especially SOL's, may not take that size at that
   price. No order-book history exists to check this.
3. **Marks are noisy.** Polymarket mids jump around, especially near a barrier, which inflates daily volatility and
   marked drawdowns at high stakes (hence the "at cost" column).
4. **Touch timing is an estimate**: a touched market is written off the day after its last untouched day in the data.
5. **Fees are assumed** as in PR #2: 0.01·p·(1−p) per share at the traded price.
6. Nothing here changes the live page or its rules. Read-only research: no orders, no keys.

## Files and rerun

- `model/stakes_bt.py`: live-book entries, the account simulation with cap, loss-cluster and stress columns, the two
  sizings, and the 1% check against `trend_bt`. Writes `reports/stakes_summary.csv`, `stakes_sweep.csv`,
  `stakes_clusters.csv`, `stakes_entries.csv`, `stakes_equity_daily.csv.gz`.
- `model/report_stakes.py`: `reports/fig_stakes_*.png` and `reports/stakes_tables.md`.
- `tests/test_stakes.py`: the simulation matches `trend_bt.simulate_legs` at any stake, the cash cap, losses, stress.

```
python3 model/stakes_bt.py        # seconds, from data/derived/pm_panel_band.parquet
python3 model/report_stakes.py
```

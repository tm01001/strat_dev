# View-free selling rules: test plan (fixed before running)

Written 19 Dec 2026, before any of these rules were run. Committed on its own so the plan can be checked against the
results. Results will go to `reports/view_free_rules.md`; code in `model/viewfree_bt.py`.

## Question

The live page's best bets need two hurdles: the market hurdle (Polymarket bid at or above the smile fair value) and
the view hurdle (bid above the fair value at a realised-vol view, the HAR forecast by default). The view hurdle was
never backtested, and in Stressed regimes it blocks the sales the backtest liked. Which rule, using only market
prices and no vol forecast, should drive the live page?

## Data (unchanged from Step 4)

- The Step 4 Polymarket panel, `data/derived/pm_panel.parquet`: YES price at 12:00 UTC per market and day, treated
  as the mid; Binance spot at 12:00; the day's 08:00 Deribit smile; the regime of bar D−1. Days after the level was
  touched are already dropped.
- **Monthly ladders are the primary sample.** Yearly and by-date ladders have one completed event per coin and fair
  values on Mondays only; their figures go to the CSVs and are anecdotal.
- Only events whose window has fully passed (21 Nov 2024 to 30 Nov 2026).

## Fills, fees, P&L (unchanged from Step 4)

- bid = mid − 1c (primary). mid − 0.5c is a sensitivity in the CSVs.
- fee = 0.01 × bid × (1 − bid) per $1 payout. net = bid − fee.
- Seller P&L per $1 payout = net − 1{resolved YES}, settled on Polymarket's actual resolution.

## Fair values

- **q**: the smile's local-vol fair value already in the panel (`q_lv`).
- **q_hi**: the same PDE on an ask smile = the day's mid smile with every vol scaled by (1 + h). h is Deribit's
  quoted relative half-spread, (ask − bid) / 2 / vega / mark iv, median over options with 2-45 day expiries and
  |delta| ≤ 0.8 on the live book of 19 Dec 2026 19:02 UTC (`data/derived/deribit_spreads.json`): **BTC 1.48%,
  ETH 1.66%, SOL 1.17% of vol** (about 1 vol point). Deribit's free history has no order books, so applying one
  day's spread to every past day is an **estimate**. The saved 18 Dec snapshots gave 1.24%, 1.31% and 0.96%; recent
  fills printed only 0.1% to 0.6% away from Deribit's mark, so the quoted figure is the conservative one.
  q_hi = max(q, PDE on the ask smile), as in the live band.
- **wick allowance** wk = |delta per 1% move| × wick % of spot (BTC 0.2%, ETH 0.3%, SOL 0.5%, from
  `config/monitor.json`), delta from the mid PDE, as in `lv_touch.run`.

## Rules (no vol forecast in any of them)

| id | rule | sell YES when |
|---|---|---|
| R0 | everything (reference) | always |
| R1 | market hurdle (baseline, the Step 4 "rich-only" rule) | net > q |
| R2 | ask-smile hurdle | net > q_hi |
| R3a–R3d | minimum edge over fair, in cents | net − q ≥ 0.25c, 0.5c, 1c, 2c (0.25c is the live best-bet floor) |
| R4a–R4c | minimum edge over fair, relative | net − q ≥ 10%, 25%, 50% of q |
| R5 | market hurdle with the live wick allowance | net − wk > q |

Each rule runs in **all regimes** and in **Stressed only** (regime rules unchanged).
That is 11 rules × 2 = 22 variants: with this many, the best-looking one is flattered by chance, so the decision
rule below is fixed now.

## Statistics (as in `reports/backtest_v2.md`)

- Mean P&L per trade (one market on one day), c per $1, standard errors clustered by event (MIN_CLUSTERS = 5).
- By coin; by coin × regime; all coins pooled (clustered by settlement month, because BTC, ETH and SOL events of the
  same month share one market path).
- Robustness: the two halves of the sample (events settling Dec 2024–Nov 2025 vs Dec 2025–Nov 2026), and
  good-smile days only.

## Decision rule for the live page (fixed now)

Start from R1, all regimes. Switch to another variant only if all of these hold:

1. it raises mean P&L per trade over R1 for at least two of the three coins;
2. it raises pooled mean P&L per trade over R1 in both halves of the sample;
3. it keeps at least 150 monthly-ladder trades per coin over the two years (fewer is too noisy to rank).

If several variants qualify, take the one with the highest pooled t-statistic; on a tie of judgement, the simpler one.

## $10,000 equity curve (sizing rule fixed now; an assumption, not a recommendation)

- Monthly ladders only. One $10,000 account per coin, and an "all three coins" account: $10,000 split equally into
  three $3,333.33 sub-accounts (one per coin), not rebalanced.
- Every market-day that passes the rule is one entry: buy NO (sell YES) at the bid above; cost per $1 payout =
  1 − bid + fee.
- **Stake: 1% of the account's current value** (cash plus open NO positions marked at 1 − YES mid at 12:00 UTC).
- **No leverage:** if a day's entries cost more than the cash on hand, all of that day's stakes are scaled down pro
  rata. Repeated entries in the same market on later days add to the position (as in the per-trade statistics).
- Settlement: an untouched market pays $1 per NO share at its window end. A touched market is worth 0 from the
  estimated touch day, the day after its last untouched panel row (the panel drops touched days; estimate, within a
  day). A missing price keeps the last mark.
- Reported per variant: final value, total return, maximum drawdown, worst calendar month, peak share of the account
  deployed, and how many days the no-leverage cap scaled entries down.

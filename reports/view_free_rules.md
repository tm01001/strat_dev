# View-free selling rules: which rule should drive the live page?

19 Dec 2026. Coins: BTC, ETH, SOL. Polymarket monthly ladders, trade days 21 Nov 2024 to 30 Nov 2026 (completed
events only). The plan (rules, statistics, decision rule and the $10,000 sizing) was written and committed before
anything was run: `reports/view_free_rules_spec.md` (commit 807bd3e). Every number below comes from the CSVs in
`reports/vf_*.csv`; `reports/view_free_rules_tables.md` has every table.

Labels follow the repo convention: **reported** (as the source published it), **derived** (computed from reported
data), **estimate** (rests on a proxy or assumption). All P&L figures are derived. The ask-smile fair value (rule R2)
is an estimate, and the $10,000 sizing rule is an assumption.

## Summary

- **The plan's decision rule picks "edge ≥ 1c, Stressed only" (R3c, Stressed).** Sell YES (buy NO) when the
  Polymarket bid, net of the taker fee, is at least 1c above the smile's local-vol fair value, and only when the
  coin's regime is Stressed. No vol forecast is involved.
  - Monthly ladders, bid = mid − 1c: **+9.7c (BTC), +10.1c (ETH), +7.3c (SOL) per $1 payout per trade**, t = 3.9,
    3.7 and 2.3. All coins pooled: +8.7c, t 4.4, on 790 trades over 24 settlement months.
  - Positive in both halves of the sample for every coin, and on good-smile days only.
- **$10,000 split across the three coins (1% of the account per signal, no leverage):**

  | rule | final value | return | a year | volatility a year | Sharpe | max drawdown | worst month |
  |---|---|---|---|---|---|---|---|
  | R0 sell everything | $5,672 | −43% | −24% | 59% | −0.16 | −67% | Sep 2026, −25% |
  | R1 market hurdle, all regimes (today's backtested rule) | $15,623 | +56% | +25% | 32% | 0.86 | −39% | Aug 2025, −16% |
  | R1 market hurdle, Stressed only | $14,467 | +45% | +20% | 14% | 1.40 | −13% | Nov 2026, −5% |
  | **R3c edge ≥ 1c, Stressed only (the pick)** | **$13,218** | **+32%** | **+15%** | **10%** | **1.47** | **−6.7%** | Aug 2025, −3% |

  - Annual figures cover 2.03 years: annual return is compounded, and volatility and Sharpe come from daily changes in
    the marked account value (risk-free rate 0).
  - The pick makes the least money at a 1% stake because it trades least: it had only 6% of the account at work on
    an average day.
  - Per unit of risk it is the best of the four, with the highest Sharpe and the smallest drawdown. So it could carry
    larger stakes than the others.
  - A Sharpe measured over two years is uncertain: about ±1 at one standard error.
- **A minimum edge in cents helps, steadily.** Pooled P&L per trade rises with the threshold: +3.7c at R1 (edge > 0),
  +4.5c at 0.25c, +5.0c at 0.5c, +6.6c at 1c and +9.1c at 2c (all regimes). At 2c in Stressed only, too few trades
  are left (87 for ETH).
- **A relative threshold (edge ≥ 10%, 25%, 50% of fair) hurts.** It picks cheap far-away markets (longshots).
  At 25% and 50% the pooled P&L falls to +1.5c and +0.4c.
- **The ask-smile hurdle (R2) adds nothing.** Deribit's quoted half-spread is about 1 vol point (BTC 1.5%, ETH 1.7%,
  SOL 1.2% of vol). On these touches that raises the fair value by a median 0.14c (at most 0.85c). R2's pooled
  result is +3.8c against R1's +3.7c.
- **The live wick allowance, moved onto the market hurdle (R5), does not help either:** +3.7c pooled, about the same
  as R1. It improved BTC only.
- **The Stressed filter is what protects against direction.** This check was added after the plan (see Robustness).
  In months when the coin rose:
  - R1 in all regimes lost 4.8c per trade.
  - R1 in Stressed made +4.1c (t 2.4), and the pick made +1.5c (t 0.4).
  - The 1c threshold earned most of its extra P&L in falling months. That is the risk to watch in a rising market.
- **The live page was not changed.** "What would change on the live page" below lists what adopting the pick would
  mean: the wick allowance and the 0.25c floor would no longer apply.

## Findings

### 1. Results by rule (monthly ladders, bid = mid − 1c)

P&L in cents per $1 payout per trade (one market on one day). Standard errors are clustered by event; for the pooled
column they are clustered by settlement month, because BTC, ETH and SOL events of the same month share a market path.
t-statistics are in brackets.

| rule | BTC | ETH | SOL | all coins | trades (pooled) |
|---|---|---|---|---|---|
| R0 sell everything, all regimes | −1.98 (−0.9) | −0.88 (−0.4) | +0.05 (0.0) | −0.97 (−0.5) | 15,851 |
| R0 sell everything, Stressed | −1.36 (−0.5) | +3.64 (2.3) | +2.99 (1.6) | +1.92 (1.3) | 5,332 |
| R1 market hurdle, all regimes | +5.03 (1.9) | +6.32 (2.3) | +1.11 (0.3) | +3.72 (1.6) | 3,666 |
| R1 market hurdle, Stressed | +3.81 (0.9) | +7.83 (3.9) | +5.40 (2.5) | +5.68 (2.9) | 1,718 |
| R2 ask-smile hurdle, all regimes | +5.72 (2.4) | +6.31 (2.1) | +1.27 (0.4) | +3.79 (1.7) | 2,934 |
| R3a edge ≥ 0.25c, all regimes | +6.38 (2.3) | +7.29 (2.2) | +1.53 (0.4) | +4.48 (1.8) | 2,919 |
| R3b edge ≥ 0.5c, all regimes | +7.38 (2.5) | +7.61 (2.1) | +1.93 (0.5) | +5.01 (1.9) | 2,349 |
| R3c edge ≥ 1c, all regimes | +10.06 (3.9) | +9.98 (2.4) | +2.70 (0.6) | +6.63 (2.2) | 1,591 |
| **R3c edge ≥ 1c, Stressed** | **+9.72 (3.9)** | **+10.11 (3.7)** | **+7.29 (2.3)** | **+8.69 (4.4)** | **790** |
| R3d edge ≥ 2c, Stressed | +15.84 (6.2) | +15.65 (5.8) | +6.95 (2.0) | +11.27 (5.3) | 401 |
| R4a edge ≥ 10% of fair, Stressed | +5.54 (1.7) | +6.55 (3.8) | +4.47 (3.2) | +5.33 (3.2) | 1,033 |
| R4b edge ≥ 25% of fair, all regimes | +3.22 | +3.06 | +0.04 | +1.50 (0.9) | 1,103 |
| R5 market hurdle net of wick, all regimes | +5.71 (2.3) | +5.81 (2.0) | +0.83 (0.3) | +3.65 (1.6) | 2,477 |

![P&L per trade by rule](fig_vf_pnl_by_rule.png)

- **Stressed only beats all regimes for SOL under every rule, and for ETH under every rule but the 2c threshold.**
  For BTC it is mixed: lower for R1, R2, R3a–R3c and R5, higher for R3d and the relative rules. BTC also did well in
  Calm, where R3c made +12.0c on 167 trades (`vf_by_regime.csv`).
- **The pick trades about 5% of market-days:** 220 BTC, 202 ETH and 368 SOL trades in two years, 14 to 21 events
  each. Its mean edge over fair was 2.4c, and the mean YES price was 21.6c.
- **Most of the pick's trades are reaches** (497 of 790), as with every hurdle rule. That is the side that won in this
  falling market. Its dips were positive too: +5.2c pooled, against −0.4c for R1 in all regimes (`vf_by_side.csv`).

### 2. The plan's decision rule

The plan said: start from R1 in all regimes, and switch only to a variant that

1. beats R1's P&L per trade for at least two coins,
2. beats it in both halves of the sample, pooled, and
3. keeps at least 150 trades per coin.

Among the variants that qualify, take the highest pooled t-statistic (`vf_decision.csv`).

| variant | coins better than R1 | both halves better | fewest trades per coin | qualifies | pooled t |
|---|---|---|---|---|---|
| **R3c edge ≥ 1c, Stressed** | 3 | yes | 202 | **yes** | **4.43** |
| R4a edge ≥ 10% of fair, Stressed | 3 | yes | 266 | yes | 3.24 |
| R3b edge ≥ 0.5c, Stressed | 3 | yes | 313 | yes | 3.19 |
| R2 ask-smile hurdle, Stressed | 3 | yes | 371 | yes | 2.97 |
| R1 market hurdle, Stressed | 2 | yes | 465 | yes | 2.87 |
| R3c edge ≥ 1c, all regimes | 3 | yes | 411 | yes | 2.20 |
| R3d edge ≥ 2c, Stressed | 3 | yes | 87 | no (too few trades) | 5.32 |
| R2 ask-smile hurdle, all regimes | 2 | no | 735 | no | 1.65 |
| R5 market hurdle net of wick, all regimes | 1 | no | 676 | no | 1.63 |
| R4b / R4c (25%, 50% of fair) | 0–1 | – | 68–243 | no | – |

Eleven of the twenty variants qualify, so the choice among them rests on the t-statistic. A t of 4.4 picked as
the best of 20 is flattered by the selection; read it as "clearly positive in this sample", not as a 1-in-100,000
result. It also rests on 24 settlement months in one falling market.

### 3. The $10,000 account

![$10,000 split across the three coins](fig_vf_equity.png)

![$10,000 per coin](fig_vf_equity_by_coin.png)

| account | rule | final | return | a year | volatility a year | Sharpe (daily) | Sharpe (monthly) | max drawdown | worst month | average deployed | days capped |
|---|---|---|---|---|---|---|---|---|---|---|---|
| BTC $10,000 | R0, all regimes | $1,569 | −84% | −60% | 75% | −0.78 | −0.97 | −88% | Oct 2025, −48% | 73% | 406 |
| BTC $10,000 | R1, all regimes | $16,550 | +66% | +28% | 33% | 0.92 | 0.99 | −26% | Nov 2026, −19% | 24% | 14 |
| BTC $10,000 | R1, Stressed | $11,370 | +14% | +7% | 19% | 0.43 | 0.45 | −26% | Nov 2026, −17% | 10% | 12 |
| BTC $10,000 | R3c, Stressed | $12,680 | +27% | +12% | 14% | 0.88 | 1.59 | −15% | Mar 2026, −2% | 5% | 0 |
| ETH $10,000 | R0, all regimes | $2,952 | −70% | −45% | 67% | −0.54 | −0.66 | −83% | Nov 2026, −29% | 76% | 415 |
| ETH $10,000 | R1, all regimes | $21,190 | +112% | +45% | 39% | 1.15 | 1.08 | −33% | Nov 2026, −11% | 22% | 24 |
| ETH $10,000 | R1, Stressed | $15,410 | +54% | +24% | 13% | 1.65 | 2.37 | −11% | Jul 2025, −3% | 11% | 10 |
| ETH $10,000 | R3c, Stressed | $12,990 | +30% | +14% | 9% | 1.51 | 1.96 | −5% | Jul 2025, −2% | 4% | 0 |
| SOL $10,000 | R0, all regimes | $12,490 | +25% | +12% | 74% | 0.54 | 0.50 | −68% | Jan 2025, −38% | 78% | 408 |
| SOL $10,000 | R1, all regimes | $9,124 | −9% | −4% | 56% | 0.22 | 0.27 | −69% | Aug 2025, −42% | 36% | 23 |
| SOL $10,000 | R1, Stressed | $16,620 | +66% | +28% | 23% | 1.21 | 1.25 | −17% | Sep 2026, −8% | 17% | 6 |
| SOL $10,000 | R3c, Stressed | $13,980 | +40% | +18% | 17% | 1.05 | 1.19 | −16% | Aug 2025, −9% | 9% | 0 |
| all coins $10,000 | R0, all regimes | $5,672 | −43% | −24% | 59% | −0.16 | −0.18 | −67% | Sep 2026, −25% | 76% | 470 |
| all coins $10,000 | R1, all regimes | $15,623 | +56% | +25% | 32% | 0.86 | 0.75 | −39% | Aug 2025, −16% | 27% | 30 |
| all coins $10,000 | R1, Stressed | $14,467 | +45% | +20% | 14% | 1.40 | 1.88 | −13% | Nov 2026, −5% | 13% | 18 |
| all coins $10,000 | R3c, Stressed | $13,218 | +32% | +15% | 10% | 1.47 | 2.19 | −7% | Aug 2025, −3% | 6% | 0 |

- **Annual figures:**
  - The accounts run 2.03 years (21 Nov 2024 to 2 Dec 2026); annual return is the compounded rate over that span.
  - Volatility and the daily Sharpe (risk-free rate 0) come from daily changes in the account value marked at the
    Polymarket mid: mean × 365 / (standard deviation × √365). The monthly Sharpe uses month-end values.
  - The daily figure is the lower of the two for the Stressed rules, so it is the conservative one.
  - With two years of data, a Sharpe ratio is uncertain: one standard error, √((1 + S²/2) / years), is about 0.8 at a
    Sharpe of 0.9 and 1.0 at 1.5. A Sharpe of 1.5 here has a 95% range of roughly −0.5 to 3.5.
  - These are derived from an assumed sizing rule, in one falling market (see Caveats).

- **How the account works (assumption, fixed in the plan):**
  - Every market-day that passes the rule buys NO with 1% of the account's current value (cash plus open positions
    marked at the Polymarket mid).
  - A day's entries are scaled down if they would cost more than the cash on hand (no leverage). "Days capped"
    counts those days.
  - An untouched market pays $1 per NO share at its window end. A touched market is written off the day after its
    last untouched observation (estimate, within a day).
- **Selling everything loses most of the account** (BTC −84%, ETH −71%). With 5,000+ entries per coin, the account
  is fully invested most of the time and the spread and fee compound against it.
- **R1 in all regimes makes the most for BTC and ETH, but SOL lost 9%** with a 69% drawdown (August 2025).
- **The pick's 1% stake leaves most of the money idle.** Larger stakes would scale its returns and drawdowns roughly
  in proportion, until the no-leverage cap binds. That was not tested and is not a recommendation.
- Highest final value of any variant: R3a (edge ≥ 0.25c, all regimes), $16,305, with a −35% drawdown.
- Every variant's account is in `vf_equity_summary.csv`; daily values are in `vf_equity_daily.csv.gz`.

## Robustness

- **Halves of the sample** (pooled, c per $1; events settling Dec 2024–Nov 2025 vs Dec 2025–Nov 2026):
  - R1, all regimes: +5.9 then +2.1.
  - The pick: +12.8 then +6.2.
  - Second half by coin for the pick: BTC +8.2, ETH +8.3, SOL +3.6.
  - Every qualifying variant weakened in the second half.
- **Good-smile days only:**
  - The pick: BTC +9.4, ETH +9.2, SOL +10.4, pooled +9.6.
  - R1 in all regimes: pooled +4.7.
- **Tighter fill, bid = mid − 0.5c:** the ordering holds. The pick makes +7.4c pooled and R1 in all regimes +2.6c.
  A tighter fill lets more marginal trades through the hurdle.
- **Up months vs down months.** This diagnostic was added after the plan, because every hurdle rule leans towards
  selling reaches. A month is "up" if Binance spot at the event's last observation was above its first. Pooled,
  c per $1 (t):

  | rule | down months (44 coin-months) | up months (34) |
  |---|---|---|
  | R1, all regimes | +7.7 (2.7) | −4.8 (−1.5) |
  | R1, Stressed | +6.1 (2.4) | +4.1 (2.4) |
  | R3c edge ≥ 1c, all regimes | +13.1 (3.9) | −7.7 (−2.1) |
  | **R3c edge ≥ 1c, Stressed** | **+10.3 (4.1)** | **+1.5 (0.4)** |
  | R4a edge ≥ 10% of fair, Stressed | +5.4 (2.8) | +4.8 (2.6) |

  - Without the regime filter, every hurdle rule lost money in up months. The Stressed filter is what keeps the
    rules positive when the coin rises.
  - The 1c threshold adds its extra P&L in down months. In up months the pick did +1.5c on 147 trades, against +4.1c
    for plain R1 in Stressed.
  - SOL's up months were negative for the market hurdle and every cent threshold in Stressed (pick: −4.1c).
    BTC and ETH were positive (pick: +9.2c and +10.6c).
  - This is the main reason to watch the pick closely once a rising market arrives. The fallback is R1 in Stressed:
    the plan's runner-up on direction, with less per-trade edge.
- **Yearly and by-date ladders** have one completed event per coin, so their results are anecdotes and are not used.
  The pick made +8.9c on yearly ladders (255 trades, all coins) and +14.1c on by-date ladders (44 trades).

## What would change on the live page

These would apply only if Tim approves the pick. This PR leaves `model/monitor.py`, `config/monitor.json` and
`model/regime_core.py` untouched.

| live-monitor part today | with the pick |
|---|---|
| Best bet = passes market hurdle **and** view hurdle (HAR view), view edge ≥ 0.25c | Best bet = bid − fee − fair ≥ 1c **and** regime Stressed |
| View hurdle, q_view at the HAR forecast (or a set view) | No longer used for best bets. It can stay as an information column. |
| Wick allowance (0.2% / 0.3% / 0.5% of spot through delta), inside the view hurdle | No longer applies. Moved onto the market hurdle (R5), it did not help. The 1c minimum covers a typical allowance (median 0.1c, mean 0.4c to 0.5c on these markets). |
| 0.25c minimum view edge | No longer applies. Replaced by the 1c minimum edge over fair. |
| Market hurdle: bid ≥ fair, before fee | Net of fee (bid − fee), as in every backtest |
| "Robust to +10 vols" fragility flag (view ± 10 vols) | No longer applies. The ask-smile band is a possible information flag, but as a hurdle it added nothing. |
| Ranking by view edge per capital per day | Rank by edge over fair (net of fee) per capital per day |
| Regime shown but not used for best bets | Gates best bets: Stressed only. Markets passing the 1c edge in other regimes would show as "edge, not Stressed". |

At the 19 Dec 11:30 UTC run, BTC and ETH were Stressed and SOL was Trending down. Under the pick, best bets would come
from BTC and ETH, and none from SOL until it turns Stressed.

## Method

- **Panel:** Step 4's `data/derived/pm_panel.parquet`, unchanged.
  - The YES price at 12:00 UTC is taken as the mid.
  - Days after a touch are dropped. Only events whose window has fully passed are traded.
  - The regime is bar D−1's (no look-ahead). Regime rules are unchanged.
- **Fills:** bid = mid − 1c (mid − 0.5c in the CSVs). Fee = 0.01 × bid × (1 − bid). P&L = bid − fee − 1{resolved YES}.
- **Fair value q:** Step 4's local-vol PDE on the day's 08:00 Deribit smile, interpolated to the window end.
  Recomputed here with the same code as a check: maximum difference 0.0.
- **Ask-smile fair q_hi (R2), an estimate:**
  - The same PDE with every smile vol scaled by (1 + h). q_hi = max(q, that value).
  - h is Deribit's quoted relative half-spread, (ask − bid) / 2 / vega / mark iv. It is the median over options with
    2-45 day expiries and |delta| ≤ 0.8, on the live book of 19 Dec 2026 19:02 UTC (reported quotes; derived h).
  - Deribit's free history has trades but no order books, so this one day's spread is applied to every past day.
  - The 18 Dec snapshots gave similar values: 1.24%, 1.31% and 0.96%.
  - Recent fills printed only 0.1% to 0.6% of vol away from Deribit's mark (`data/derived/deribit_spreads.json`), so
    the quoted spread is the conservative choice.
- **Wick allowance (R5):** |delta per 1% move| × the live allowance (BTC 0.2%, ETH 0.3%, SOL 0.5% of spot), with
  delta from the same PDE, as `lv_touch.run` computes it.
- **Statistics:** as in `reports/backtest_v2.md`. Means use standard errors clustered by event (pooled: by settlement
  month). With fewer than 5 clusters only the mean is reported. Cells under about 10 clusters are anecdotal.

## Caveats

1. **One falling market.** All three coins fell over the sample (BTC −38%, ETH −47%, SOL −73%; reported, Binance).
   Every hurdle rule leans towards selling reaches, which won. The Stressed filter held up in up months, but those
   are 13 months, and the pick was flat in them.
2. **Selection.** 22 variants were run. The decision rule was fixed in advance, but the winner's t-statistic is still
   flattered by being the best of many.
3. **Fills are assumed.** There are no historical Polymarket order books: the backtest sells at mid − 1c with no size
   limit. The pick sells markets with a mean YES price of 22c, where books are usually deeper than on longshots.
   The fee schedule is the brief's, not verified.
4. **Same-path concentration.** Repeated daily entries in the same market add up, and all the markets of a month
   share one path, so the effective sample is far smaller than the trade count (ESS 190 for the pick's 790 trades).
   The "worst cluster" columns in the CSVs can rest on a single trade: for the Stressed rules it is January 2026,
   one BTC dip sold and touched (−93c).
5. **The $10,000 sizing is an assumption** chosen for readability (1% per signal, no leverage, no rebalancing). It is
   not an optimised or recommended stake.
6. **The R2 ask smile is an estimate** (one day's quoted spread applied to two years).

## Files and rerun

    python3 model/deribit_spreads.py                  # Deribit quoted spread (live book) -> data/derived/deribit_spreads.json
    python3 model/viewfree_bt.py                      # band repricing (~25 min, 4 workers) + reports/vf_*.csv
    python3 model/viewfree_bt.py --tables-only        # tables and equity curves from data/derived/pm_panel_band.parquet
    python3 model/report_vf.py                        # charts and reports/view_free_rules_tables.md

- `model/viewfree_bt.py`: rules, ask-smile and delta repricing, statistics, decision rule, $10,000 accounts.
- `model/deribit_spreads.py`: Deribit quoted and effective half-spreads.
- `model/report_vf.py`: charts and the generated tables.
- `tests/test_viewfree.py`: rule masks, ask-slice monotonicity and delta sign, account simulation and the no-leverage
  cap.
- Outputs:
  - `reports/vf_by_rule.csv`: by coin, ladder kind, fill and rule.
  - `vf_by_regime.csv`, `vf_halves.csv`, `vf_good_only.csv`, `vf_by_side.csv`, `vf_by_direction.csv`.
  - `vf_decision.csv`.
  - `vf_equity_summary.csv`, `vf_equity_daily.csv.gz`.

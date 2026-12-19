# Alternative Stressed-regime definitions: test plan (fixed before running)

Written 19 Dec 2026, before any P&L was computed for these definitions. Committed on its own, with the signal code
and the overlap tables (which use no outcomes), so the plan can be checked against the results. Results will go to
`reports/stress_defs.md`; code in `model/stress_defs_bt.py`.

## Question

The live page sells (buys NO) with rule R3c (bid − fee − smile fair ≥ 1c) only when a coin's regime is Stressed
(PR #2). Stressed today means **HAR forecast above implied vol, or 7-day realised vol more than 1.3× the 30-day**
(`regime_core.py`: VRP < 0 or RATIO > 1.3). The HAR half looks backwards and depends on a realised-vol model. Would a
definition built from market prices (Deribit term structure, implied vol against its own range, a recent large move),
alone or combined with HAR, pick better days for R3c?

The live regime rules are not changed by this work. Any change needs Tim's approval.

## Data, selling rule, fills (unchanged from PR #2)

- Step 4 Polymarket panel with the ask band, `data/derived/pm_panel_band.parquet`: YES price at 12:00 UTC (the mid),
  the day's 08:00 smile fair value `q_lv`, regime of bar D−1, Polymarket's resolution. Completed events only
  (21 Nov 2024 to 30 Nov 2026).
- **Monthly ladders, bid = mid − 1c, is the primary sample.** mid − 0.5c is a sensitivity in the CSVs.
- fee = 0.01 × bid × (1 − bid); net = bid − fee; seller P&L per $1 payout = net − 1{resolved YES}.
- Every variant trades **R3c only**: net − q_lv ≥ 1c. The variants differ only in which days count as "Stressed".

## Signals for trade day D (per coin)

Nothing known after D 10:00 UTC is used; the panel is observed at 12:00 UTC. "Implied" is the regime's implied vol:
Deribit DVOL for BTC and ETH, the 30-day ATM smile vol for SOL (as in `regime_core.py`). Parameters were set from
convention before any P&L, and only checked for how often each signal fires.

| id | signal | definition |
|---|---|---|
| H | HAR above implied | bar D−1: implied − HAR forecast < 0 (half of today's rule) |
| R | realised-vol spike | bar D−1: RV7 / RV30 > 1.3 (the other half of today's rule) |
| T | inverted term structure | day D's 08:00 smile: ATM vol at 7 days > ATM vol at 30 days (total variance interpolated in time; when D's smile needed trades to 24:00, D−1's smile is used) |
| V | implied high in its own range | bar D−1's implied at or above the 80th percentile of its last 90 daily bars (at least 60 observations) |
| M | recent large move | the largest \|daily close-to-close return\| over the last 7 bars (to bar D−1) ≥ 2.5 implied daily standard deviations, using the implied of the bar before each move ÷ √365 |

**Today's Stressed = H or R.** The code checks that H or R reproduces the stored regime on every day (it does).

## Overlap, measured before any P&L (`reports/sd_overlap_*.csv`)

Days with every signal defined: 758 BTC, 758 ETH, 690 SOL (SOL's implied starts 21 Nov 2024 and needs 60 days).
"Candidate days" are coin-days with at least one monthly market passing R3c (789 coin-days); they use prices and fair
values but no outcomes.

| signal | fires (all days) | fires (candidate days) | share of its days outside today's Stressed | median run (days) | 30-day return when on / off |
|---|---|---|---|---|---|
| H HAR > implied | 32% | 42% | 0% (part of the rule) | 5 | −11% / +4% |
| R RV7/RV30 > 1.3 | 15% | 21% | 0% (part of the rule) | 5 | −8% / +0.5% |
| T inverted term structure | 37% | 47% | 44% | 2 | −5% / +2% |
| V implied ≥ 80th pct of 90 days | 24% | 33% | 44% | 2 | −7% / +1% |
| M move ≥ 2.5 sd in 7 days | 13% | 20% | 3% | 7 | −13% / +1% |
| Today's Stressed (H or R) | 37% | 46% | – | 4.5 | −10% / +4% |

Pairwise agreement (phi correlation, all coins stacked, all days; candidate days within ±0.1):

|   | H | R | T | V | M |
|---|---|---|---|---|---|
| H | 1 | 0.33 | 0.31 | 0.23 | 0.45 |
| R |   | 1 | 0.29 | 0.19 | 0.63 |
| T |   |   | 1 | 0.29 | 0.33 |
| V |   |   |   | 1 | 0.26 |
| M |   |   |   |   | 1 |

What this says, before any P&L:

- **M is redundant with today's rule.** 97% of large-move days are already Stressed (87% are H days, 75% are R days;
  Spearman of the underlying scores, M vs R: 0.82). As an add-on it would change 0.4% of days. It can only matter as
  a filter (narrowing Stressed to post-shock days).
- **T and V carry new information.** About 44% of the days each fires are outside today's Stressed, and their
  correlation with H is only 0.2–0.3. They are also choppy: a median run of 2 days against 5 for H.
- **Every signal leans to falling markets.** When on, the coin's prior 30-day return averages −5% (T) to −13% (M).
  T leans least. In a bear-heavy sample this flatters every Stressed definition alike.
- Signals fire for all three coins together on 21% (V) to 36% (today's rule) of the days any coin fires.

## Variants (14, all with R3c)

| id | Stressed when | role |
|---|---|---|
| ALL | always (no regime filter) | reference |
| CUR | H or R | **baseline: today's live rule** |
| H, R, T, V, M | that signal alone | each alone (H and R split today's rule) |
| CUR&T, CUR&V | today's rule and T (or V) | tighten today's rule |
| CUR\|T, CUR\|V | today's rule or T (or V) | widen today's rule |
| VOTE2 | at least 2 of H, T, V, M | HAR plus the three market signals |
| MKT2 | at least 2 of T, V, M | market prices only |
| MKT1 | any of T, V, M | market prices only |

CUR&M and CUR|M are left out: by the overlap above they are within 0.4% of days of M and CUR.

## Statistics (as in PR #2)

- Mean P&L per trade (one market on one day), c per $1, standard errors clustered by event (per coin) or by
  settlement month (all coins pooled). MIN_CLUSTERS = 5.
- By coin and pooled; the two halves of the sample (events settling Dec 2024–Nov 2025 vs Dec 2025–Nov 2026);
  good-smile days only; up vs down months (the coin's spot at the event's last panel day vs its first, as in PR #2's
  `event_direction`); reach vs dip.
- $10,000 accounts, sizing unchanged from PR #2 (assumption): monthly ladders, 1% of current account value per
  signal, no leverage, NO positions marked at 1 − YES mid. One account per coin, and an all-coins account
  ($3,333.33 per coin, not rebalanced). Reported: final value, total and annual return, annual volatility, **Sharpe
  (daily changes, 365 days a year, risk-free 0)**, maximum drawdown, worst month, average share deployed; Sharpe in
  each half (calendar days before / from 1 Dec 2025); mean monthly account return in months the coin rose vs fell.
- For information only: a paired circular block bootstrap of the all-coins Sharpe difference against CUR (30-day
  blocks, 2,000 resamples, fixed seed): the share of resamples in which the variant's Sharpe is higher.

## Decision rule (fixed now)

Keep CUR unless a variant meets **all** of:

1. higher Sharpe than CUR on the all-coins $10,000 account;
2. higher Sharpe than CUR on at least two of the three per-coin accounts;
3. higher all-coins Sharpe than CUR in both halves;
4. pooled P&L per trade in up months at least CUR's (protects against picking a definition that only wins in falls);
5. at least 150 monthly-ladder trades per coin.

If several qualify, take the highest all-coins Sharpe; where two are within 0.1 of each other, the one with fewer
inputs. The outcome is a recommendation for Tim, not a change to the live page.

## Sensitivity (reported, not used for the decision)

Single-signal variants with other parameters: T with a 2-vol-point margin (7d − 30d ≥ 2); V at the 70th and 90th
percentile, and over 180 bars; M at 2.0 and 3.0 sd, and over 14 bars. Also every variant at bid = mid − 0.5c.

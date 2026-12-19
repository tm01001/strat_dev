# Alternative Stressed-regime definitions: does anything beat today's rule?

19 Dec 2026. Coins: BTC, ETH, SOL. Polymarket monthly ladders, trade days 21 Nov 2024 to 30 Nov 2026 (completed
events only). Every definition trades the live selling rule R3c (sell YES when bid − fee − smile fair ≥ 1c, from
PR #2), so the only thing that changes is which days count as Stressed. The plan (signals, the 14 definitions,
statistics and decision rule) was written and committed before any P&L was run, together with the overlap
measurements, which use no outcomes: `reports/stress_defs_spec.md` (commit 6d1f5de). Every number below comes from
`reports/sd_*.csv`; `reports/stress_defs_tables.md` has every table.

Labels follow the repo convention: **reported** (as the source published it), **derived** (computed from reported
data), **estimate** (rests on a proxy or assumption). All signals and P&L figures are derived. The $10,000 sizing rule
is an assumption, unchanged from PR #2.

## Summary

- **Keep today's rule.** No alternative met the plan's decision rule. None had a higher Sharpe than today's
  definition on the all-coins $10,000 account (1.47).
- **Today's rule is HAR above implied *or* a realised-vol spike** (7-day realised more than 1.3× the 30-day). It is
  not HAR alone. The spike half adds 5% of all coin-days (13% of Stressed days).
- **The three new inputs are partly redundant:**
  - **"Recent large move" is already in today's rule.** 97% of large-move days are already Stressed: the realised-vol
    spike catches them. Adding it would change 0.4% of days.
  - **Term structure and implied-vs-range are new information.** About 44% of the days each one fires are outside
    today's Stressed, and their correlation with HAR is only 0.2 to 0.3.
- **But the days they add are not good days to sell:**
  - **An inverted term structure is the worst signal tested.** On its own: Sharpe 0.48, +5.1c per trade (t 1.9),
    and it lost in months when the coin rose. Adding it to today's rule cut the Sharpe to 0.81 (with "or") or 1.07
    (with "and"). The bootstrap puts every definition containing it below today's rule in 95% to 99.5% of
    resamples. This is the one firm result.
  - **Implied high in its 90-day range earns the most per trade but is riskier.** On its own: +10.3c per trade, but
    Sharpe 1.19, and weak on SOL. Today's rule or V made more money ($14,824 against $13,218) with a deeper drawdown
    (−11.7% against −6.7%). Its Sharpe (1.42) was the same within noise.
- **Combinations:**
  - **"2 of HAR, term structure, implied range, large move" came close but did not beat today's rule:** Sharpe 1.37,
    $13,330, +9.2c per trade (t 4.5).
  - **The best definition without HAR is "2 of term structure, implied range, large move":** Sharpe 1.24, $12,592,
    +9.3c per trade (t 4.9). It gives up about 0.2 Sharpe for dropping HAR.
- **One pattern worth watching (not a change):** the shock-based signals held up in months when the coin rose:
  - realised-vol spike alone: +7.3c per trade (t 2.3);
  - large move alone: +7.8c (t 3.8, only 5 settlement months);
  - "2 of term structure, implied range, large move": +6.1c (t 2.4);
  - today's rule: +1.5c (t 0.4).
  They trade too rarely to beat today's rule over the whole sample. But they are the least tied to a falling
  market, which is the main risk in this bear-heavy sample.
- **The differences among the good definitions are small against the noise.** A two-year Sharpe has a standard error
  of about ±1. For HAR alone, the spike alone, today's rule or V, and the 2-of-4 vote, the bootstrap has the
  variant beating today's rule in 25% to 43% of resamples.
- **The live page and the live regime rules were not changed.**

## Findings

### 1. Are the signals redundant? (measured before any P&L)

![How often one signal fires when another does](fig_sd_overlap.png)

Read across a row: when the row signal fires, the share of its days on which the column signal also fires. All coins
stacked, 2,206 coin-days.

| signal | fires: BTC / ETH / SOL | share of its days outside today's Stressed | median run | prior 30-day return when on / off |
|---|---|---|---|---|
| H HAR forecast > implied | 24% / 32% / 41% | (part of the rule) | 5 days | −11% / +4% |
| R RV7/RV30 > 1.3 | 17% / 15% / 14% | (part of the rule) | 5 days | −8% / +0.5% |
| T inverted term structure (7-day ATM > 30-day ATM) | 32% / 38% / 42% | 44% | 2 days | −5% / +2% |
| V implied ≥ 80th percentile of its last 90 days | 25% / 27% / 20% | 44% | 2 days | −7% / +1% |
| M daily move ≥ 2.5 implied sd in the last 7 days | 13% / 11% / 14% | 3% | 7 days | −13% / +1% |
| Today's Stressed (H or R) | 31% / 37% / 43% | – | 4.5 days | −10% / +4% |

- **M duplicates the spike half of today's rule.** 75% of M days are R days, and the underlying scores have a
  Spearman correlation of 0.82. 87% of M days are also H days.
- **T and V are the genuinely new inputs.** Their phi correlation with H is 0.31 and 0.23, and 0.29 with each other.
  Both are choppy: they switch on and off every couple of days, against about 5 days for H.
- **Every signal leans towards falling markets.** T leans least, M most.
- The picture is the same on the 789 coin-days that had an R3c candidate (phi within ±0.1;
  `sd_overlap_pairs.csv`). Per coin, the pattern repeats (`stress_defs_tables.md`).

### 2. Results by definition (monthly ladders, bid = mid − 1c)

![Sharpe and P&L per trade by definition](fig_sd_variants.png)

P&L in cents per $1 payout per trade (one market on one day). t-statistics are in brackets. Standard errors are
clustered by event (per coin) or by settlement month (pooled). The account columns are for the all-coins $10,000
account.

| definition | BTC | ETH | SOL | pooled (trades) | Sharpe | final value | max drawdown |
|---|---|---|---|---|---|---|---|
| **Today's rule: H or R (baseline)** | **+9.7 (3.9)** | **+10.1 (3.7)** | **+7.3 (2.3)** | **+8.7 (4.4), 790** | **1.47** | **$13,218** | **−6.7%** |
| H HAR > implied | +10.9 (4.9) | +10.0 (3.5) | +7.5 (2.4) | +9.1 (4.9), 731 | 1.39 | $12,897 | −6.8% |
| R RV7/RV30 > 1.3 | +7.2 (2.0) | +11.3 (3.5) | +4.0 (1.2) | +7.1 (3.2), 389 | 1.35 | $11,301 | −3.7% |
| T inverted term structure | +8.4 (2.4) | +7.7 (1.6) | +2.0 (0.5) | +5.1 (1.9), 821 | 0.48 | $11,177 | −14.7% |
| V implied high in 90-day range | +11.8 (4.3) | +13.1 (2.4) | +5.3 (1.6) | +10.3 (3.5), 594 | 1.19 | $13,133 | −9.6% |
| M large move in 7 days | +8.9 (3.8) | +12.8 (3.9) | +6.4 (1.5) | +8.8 (5.1), 372 | 1.04 | $11,432 | −7.8% |
| Today's rule and T | +7.6 (2.5) | +11.6 (3.9) | +5.6 (1.7) | +7.7 (4.0), 544 | 1.07 | $11,743 | −6.8% |
| Today's rule and V | +10.0 (3.1) | +10.2 (2.7) | +7.2 (2.9) | +9.2 (3.6), 403 | 1.15 | $11,626 | −5.9% |
| Today's rule or T | +9.8 (3.4) | +7.5 (1.8) | +4.0 (1.1) | +6.5 (2.6), 1,067 | 0.81 | $12,527 | −14.6% |
| Today's rule or V | +11.2 (4.9) | +12.3 (3.0) | +6.5 (2.3) | +9.5 (4.2), 981 | 1.42 | $14,824 | −11.7% |
| 2 of H, T, V, M | +10.6 (4.4) | +10.9 (3.0) | +7.0 (2.5) | +9.2 (4.5), 734 | 1.37 | $13,330 | −8.0% |
| 2 of T, V, M (no HAR) | +9.6 (4.2) | +11.4 (2.9) | +7.2 (2.4) | +9.3 (4.9), 563 | 1.24 | $12,592 | −8.0% |
| Any of T, V, M (no HAR) | +9.9 (3.3) | +10.0 (2.0) | +1.6 (0.4) | +6.3 (2.2), 1,025 | 0.75 | $12,429 | −15.2% |
| No regime filter (reference) | +10.1 (3.9) | +10.0 (2.4) | +1.4 (0.4) | +6.2 (2.3), 1,536 | 1.09 | $14,858 | −22.3% |

- **Per trade, several definitions beat today's rule:** V, today's rule or V, today's rule and V, the two votes and
  H alone.
  **Per unit of risk, none does.** They either trade less (so the account diversifies less) or add riskier days.
- **SOL is where HAR earns its place.**
  - Every market-price signal is weak on SOL: T +2.0c, V +5.3c, M +6.4c, against +7.3c for today's rule and +7.5c
    for H.
  - SOL has no DVOL. Its implied is the 30-day ATM vol from trade-built smiles, and 468 of its 757 smile days are
    "thin", so V and T are noisier for SOL.
- **BTC is the opposite.** Today's rule has only a modest Sharpe on the BTC account (0.88). M (1.92), V (1.12) and
  today's rule or V (1.11) did better. Choosing a definition per coin on this sample would be
  overfitting, so the plan does not allow it.
- No regime filter here excludes SOL's days before 19 Jan 2025, which have no regime. So it differs slightly from
  PR #2's "R3c, all regimes" (1,536 trades against 1,591).

### 3. The plan's decision rule

The plan keeps today's rule unless a definition:

1. beats its all-coins Sharpe;
2. beats its Sharpe on at least two of the three per-coin accounts;
3. beats its all-coins Sharpe in both halves (calendar days before and from 1 Dec 2025);
4. does at least as well per trade in up months, pooled; and
5. keeps at least 150 trades per coin.

| definition | all-coins Sharpe (today 1.47) | coins with a higher Sharpe | halves (today 1.72 / 1.25) | up-month P&L (today +1.5c) | fewest trades per coin | qualifies |
|---|---|---|---|---|---|---|
| Today's rule or V | 1.42 | BTC | 1.42 / 1.48 | +0.4c | 277 | no |
| H HAR > implied | 1.39 | BTC | 1.63 / 1.18 | +0.4c | 183 | no |
| 2 of H, T, V, M | 1.37 | BTC | 1.45 / 1.28 | +1.9c | 206 | no |
| R RV7/RV30 > 1.3 | 1.35 | BTC | 1.44 / 1.33 | +7.3c | 111 | no |
| 2 of T, V, M (no HAR) | 1.24 | BTC | 1.31 / 1.15 | +6.1c | 173 | no |
| V implied high | 1.19 | BTC | 1.10 / 1.45 | +0.8c | 179 | no |
| Today's rule and V | 1.15 | – | 1.08 / 1.21 | +4.9c | 121 | no |
| No regime filter | 1.09 | BTC | 0.94 / 1.38 | −6.7c | 411 | no |
| Today's rule and T | 1.07 | ETH | 1.16 / 1.03 | −0.9c | 141 | no |
| M large move | 1.04 | BTC | 0.82 / 1.44 | +7.8c | 85 | no |
| Today's rule or T | 0.81 | – | 0.69 / 0.97 | −4.0c | 277 | no |
| Any of T, V, M | 0.75 | – | 0.62 / 0.95 | −7.1c | 277 | no |
| T inverted term structure | 0.48 | – | 0.24 / 0.76 | −6.4c | 213 | no |

- **Every definition fails the first test.** So the plan's answer is "keep today's rule".
- **Today's rule's lead comes from the first year.** In the second half, several definitions had a higher Sharpe:
  today's rule or V 1.48, V 1.45, M 1.44, no filter 1.38, R 1.33 and the 2-of-4 vote 1.28, against 1.25. That is a
  reason not to read too much into the ranking.

### 4. The $10,000 accounts

![$10,000 split across the three coins](fig_sd_equity.png)

![$10,000 per coin](fig_sd_equity_by_coin.png)

| definition | final value | a year | volatility a year | Sharpe | max drawdown | worst month | average share deployed |
|---|---|---|---|---|---|---|---|
| **Today's rule** | **$13,218** | **+14.7%** | **9.7%** | **1.47** | **−6.7%** | Aug 2025, −3.1% | 6% |
| Today's rule or V | $14,824 | +21.4% | 14.4% | 1.42 | −11.7% | Sep 2025, −3.0% | 7% |
| 2 of H, T, V, M | $13,330 | +15.2% | 10.8% | 1.37 | −8.0% | Aug 2025, −1.7% | 6% |
| 2 of T, V, M (no HAR) | $12,592 | +12.0% | 9.6% | 1.24 | −8.0% | Mar 2026, −1.1% | 5% |
| T inverted term structure | $11,177 | +5.6% | 13.2% | 0.48 | −14.7% | Aug 2025, −9.1% | 6% |
| No regime filter | $14,858 | +21.5% | 19.8% | 1.09 | −22.3% | Aug 2025, −10.9% | 11% |

- Sizing (assumption, as in PR #2): each signal buys NO with 1% of the account; no leverage (never binding here).
  The all-coins account is $3,333.33 per coin, not rebalanced. Annual figures cover 2.03 years. Volatility and
  Sharpe come from daily changes in the marked account value (risk-free rate 0).
- **Today's rule or V is a "more of the same, with more risk" option.**
  - It adds about 190 trades.
  - It makes $1,600 more at a 1% stake, with a drawdown nearly twice as deep.
  - At equal risk it is no better: Sharpe 1.42 against 1.47.

### 5. Up vs down months

A month is up if the coin's spot at the event's last panel day is above its first (as in PR #2). Events with
trades: 11 BTC, 15 ETH and 14 SOL down months; 12, 9 and 9 up months.

| definition | pooled P&L per trade, down months | up months (trades, settlement months) | account: mean monthly return, down / up months |
|---|---|---|---|
| Today's rule | +10.3c (t 4.1) | +1.5c (t 0.4; 147, 11) | +2.24% / −0.11% |
| R RV7/RV30 > 1.3 | +7.0c (t 2.6) | +7.3c (t 2.3; 81, 8) | +0.74% / +0.21% |
| M large move | +9.0c (t 4.3) | +7.8c (t 3.8; 61, 5) | +0.86% / +0.18% |
| 2 of T, V, M (no HAR) | +9.8c (t 4.2) | +6.1c (t 2.4; 89, 8) | +1.60% / +0.17% |
| 2 of H, T, V, M | +10.6c (t 4.1) | +1.9c (t 0.6; 120, 8) | +2.21% / −0.01% |
| H HAR > implied | +10.9c (t 5.0) | +0.4c (t 0.1; 125, 9) | +2.16% / −0.21% |
| V implied high | +12.3c (t 3.3) | +0.8c (t 0.1; 101, 7) | +2.21% / −0.10% |
| T inverted term structure | +9.2c (t 3.3) | −6.4c (t −1.1; 215, 11) | +1.79% / −0.97% |
| No regime filter | +12.1c (t 4.3) | −6.7c (t −1.8; 483, 13) | +4.33% / −1.15% |

- The account columns are the all-coins account. A calendar month counts as up when at least two of the three
  coins rose (12 up, 13 down).
- **Every definition made most of its money in falling months.** That includes today's rule, which was about flat
  in rising months.
- **Signals built on realised shocks (R, M, and the vote that includes M) were the only ones clearly positive in
  rising months.** HAR, implied-vs-range and especially the term structure depend on the market falling.
- This is a pattern to watch, not a result. The positive up-month cells rest on 5 to 8 settlement months and 61 to
  89 trades. The plan used up months only as a pass/fail check, not to rank.

### 6. Robustness

- **Halves (per trade, pooled; events settling Dec 2024–Nov 2025 / Dec 2025–Nov 2026):**
  - today's rule +12.8c / +6.2c;
  - the 2-of-4 vote +14.2c / +6.3c;
  - 2 of T, V, M +15.5c / +6.2c;
  - V +13.3c / +8.3c;
  - T +5.9c / +4.6c.
  Every definition earned less in the second year.
- **Good-smile days only (pooled):** today's rule +9.6c (t 5.0), H +10.0c, V +11.4c, the 2-of-4 vote +9.9c,
  T +6.1c. The ranking is unchanged.
- **bid = mid − 0.5c (pooled):** today's rule +7.4c, H +8.7c, V +8.6c, the 2-of-4 vote +8.2c, T +4.8c. The ranking
  is unchanged.
- **Other signal parameters (sensitivity, not used for the decision; all-coins Sharpe, today's rule 1.47):**
  - T with a 2-point margin: 1.17, much better than T's 0.48. So part of T's failure is noise in the short end
    of trade-built smiles.
  - V at the 70th percentile: 1.40 ($14,600). At the 90th: 0.85. Over 180 days: 0.95.
  - M over 14 days: 1.44 (BTC 2.39). At 2.0 sd: 1.30. At 3.0 sd: 0.78.
  - None beats today's rule. Picking the best-looking parameter after the fact would be overfitting.
- **Bootstrap** (paired, 30-day blocks, 2,000 resamples), share of resamples in which the definition's all-coins
  Sharpe beats today's rule:
  - T 0.5%, today's rule or T 1%, any of T/V/M 3%, today's rule and T 5%;
  - H 25%, V 25%, M 26%, the 2-of-4 vote 31%, R 42%, today's rule or V 43%.
- **Reach vs dip (pooled):** today's rule made +10.8c on reaches and +5.2c on dips. The 2-of-4 vote made +12.3c and
  +3.3c, T +8.6c and −0.8c. As in PR #2, the hurdle rules lean to reaches, the side that won in this falling sample.

## What this means for the live rule

1. **Keep today's Stressed definition (HAR above implied or a realised-vol spike).** No change to the live page or
   the regime rules is proposed.
2. **Do not add the term structure.** In this data it is the one input that clearly hurts, alone or combined.
3. **Treat "today's rule or implied high in range" as a risk-appetite choice, not an improvement.** It sells more
   often and made more at a 1% stake, with a deeper drawdown and the same Sharpe. If more trades are wanted, raising
   the stake under today's rule gives the same trade-off with one input fewer.
4. **If HAR is to be dropped later, "2 of term structure, implied range, large move" is the candidate.** It costs
   about 0.2 Sharpe in this sample and did better in rising months. The append-only paper track record (saved next
   step 3) is the place to watch it side by side with today's rule before any switch.

## Method notes

- Signals for trade day D use bar D−1 (closes D 08:00 UTC) and day D's 08:00 smile (trades 06:00–10:00 UTC).
  Polymarket prices are observed at 12:00 UTC.
- When D's SOL smile needed trades to 24:00 (23 days), the term structure uses D−1's smile, to avoid look-ahead.
  The fair value q_lv is unchanged from Step 4.
- The 7-day ATM vol is interpolated in total variance between fitted expiries. On 69 SOL days and 2 BTC/ETH days
  the shortest fitted expiry is beyond 7 days, so its vol stands in for the 7-day point. On 11 SOL days no expiry
  reaches 7 days, the term structure is flat and T is off.
- "Implied" is DVOL (BTC, ETH; reported by Deribit, daily close) or the 30-day ATM smile vol (SOL; derived), as in
  `regime_core.py`. The code checks that H or R reproduces the stored Stressed regime on every one of the 2,206
  coin-days.
- The overlap tables were committed with the plan before P&L was run. The signal parameters were set from convention
  and checked only for how often they fire.

## Limitations

- **24 settlement months, mostly falling.** Every definition depends on direction, and the second year was weaker
  than the first for all of them.
- **14 definitions plus 7 sensitivity variants were tried.** The best-looking one is flattered by chance. The plan's
  rule protects against switching on noise, but it cannot make the sample longer.
- Inherited from PR #2:
  - Polymarket prices are 12-hourly snapshots treated as the mid, with fills assumed 1c below.
  - The fee model and the 1% sizing are assumptions.
  - Deribit's historical smiles are built from trades, not order books. This matters most for the 7-day point that
    T uses.

## Reproduce

```
python3 model/stress_defs_bt.py --overlap-only   # signals + overlap tables (no P&L), ~5 s
python3 model/stress_defs_bt.py                  # + every variant, accounts, bootstrap, decision, ~10 s
python3 model/report_sd.py                       # charts + reports/stress_defs_tables.md
python3 -m pytest -q tests/test_stress_defs.py
```

Inputs: `data/derived/pm_panel_band.parquet` (PR #2), `data/derived/<COIN>_regimes_v2.parquet`, `data/smiles/<COIN>.parquet`.

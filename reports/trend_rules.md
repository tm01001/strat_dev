# Trending-regime rules: what should best bets do in Trending up and Trending down?

19 Dec 2026. Coins: BTC, ETH, SOL. Polymarket monthly ladders, trade days 21 Nov 2024 to 30 Nov 2026 (completed
events only), on days whose regime is Trending up or Trending down. The plan (rules, statistics, decision rule and the
$10,000 sizing) was written and committed before anything was run: `reports/trend_rules_spec.md` (commit b2bf505).
Every number below comes from `reports/trend_*.csv`; `reports/trend_rules_tables.md` has every table.

Labels follow the repo convention: **reported** (as the source published it), **derived** (computed from reported
data), **estimate** (rests on a proxy or assumption). All P&L figures are derived. The five-year check (Part B) prices
touches at flat DVOL, an estimate, and the $10,000 sizing rule is an assumption.

## Summary

- **The plan's decision rule picks "edge ≥ 1c, 14 days or less to go" (E14) for trending regimes.** On a Trending up
  or Trending down day, sell YES (buy NO) where the Polymarket bid, net of the taker fee, is at least 1c above the
  smile's local-vol fair value, **and the market's window ends within 14 days**. It sells both sides; there is no
  direction filter. It is the Stressed rule (R3c) with a time limit.
  - **+12.6c per $1 payout per trade**, all coins pooled, on 116 trades in 19 settlement months (t 8.3 with errors
    clustered by month; 6.2 with plain errors). BTC +13.0c, ETH +10.9c, SOL +13.3c.
  - Positive in Trending up (+11.2c) and Trending down (+15.8c), in 18 of the 19 months, in both halves of the
    sample, on good-smile days only, and with a tighter fill.
  - It was the only one of the twelve candidates to pass all five tests of the plan.
- **None of the three direction ideas worked well enough to use:**
  1. **Selling only against the trend** made a little (+3.7c with the market hurdle, +4.3c at 1c edge), with t below 1.
     Few against-trend markets clear the hurdle (92 trades at 1c), and BTC lost at 1c.
  2. **Raising the bar with the trend** (2c or 3c of edge on with-trend sales) was the best direction rule, at +7.5c
     (t 1.5). BTC and ETH made money, but SOL lost.
  3. **Buying YES where the ask is below smile fair lost money:** −1.3c, and −1.7c at 1c of edge. It lost in Trending
     up and won in Trending down (+10.8c on 77 trades). Added to the live book, it turned the $13,218 account into
     $9,699.
- **The five-year check (BTC and ETH, May 2021 to Nov 2026, flat DVOL prices) says the direction effect is recent:**
  - Over 2021 to 2024, touches with the trend and against it, sold at flat DVOL fair value, earned the same: +7.6c and
    +7.2c per $1.
  - Only in the Polymarket period did with-trend touches break even (−0.6c) while against-trend ones made +8.9c.
  - With-trend touches were overpriced over the whole span (selling them made +5.4c). So the premise of buying them
    fails.
  - Short-dated touches (14 days or less) made +6.7c in both periods. Their edge over longer-dated ones appears only in
    the Polymarket period, so E14's premise passes only narrowly (+0.1c over all trending sales).
- **$10,000 split across the three coins (1% of the account per trade, no leverage):**

  | account | final value | a year | volatility a year | Sharpe | max drawdown | worst month |
  |---|---|---|---|---|---|---|
  | R3c in Stressed alone (the live rule) | $13,218 | +14.7% | 9.7% | 1.47 | −6.7% | Aug 2025, −3.1% |
  | **R3c in Stressed + E14 in trends (the pick)** | **$14,098** | **+18.4%** | **10.3%** | **1.70** | **−6.8%** | Aug 2025, −2.5% |
  | R3c in Stressed + T1c (edge ≥ 1c, any expiry) in trends | $14,083 | +18.4% | 15.0% | 1.20 | −12.5% | Aug 2025, −6.1% |
  | R3c in Stressed + B2 (bar raised with the trend) in trends | $14,096 | +18.4% | 12.3% | 1.44 | −9.2% | Aug 2025, −4.6% |
  | R3c in Stressed + A1 (against the trend only) in trends | $13,615 | +16.4% | 10.5% | 1.50 | −8.8% | Aug 2025, −7.0% |
  | R3c in Stressed + C1c (buy with the trend) in trends | $9,699 | −1.5% | 25.1% | 0.06 | −34.7% | Aug 2025, −7.6% |

  - Adding E14 raises the final value by $880 and the Sharpe ratio from 1.47 to 1.70, with almost the same drawdown.
    It raises the Sharpe ratio for each coin too: BTC 0.88 to 1.05, ETH 1.51 to 1.52, SOL 1.05 to 1.26.
  - Applying the Stressed rule to trends without the time limit (T1c) makes as much money, but nearly doubles the
    drawdown.
  - On trending days alone, E14 has the highest Sharpe ratio of any rule (1.80), but it trades rarely: 116 trades on
    55 days in two years, so its account grows only 3.2% a year at a 1% stake.
- **What to watch:** the sample is small (116 trades), and the five-year history does not show short expiries beating
  long ones before Nov 2024. The selection also picked the best of twelve. Treat E14 as the best-supported rule for
  trends so far, not a proven one.
- **The live page was not changed** (another thread owns it). "What would change on the live page" below gives the
  exact rule.

## Findings

### 1. Results by rule (monthly ladders, trending days, bid/ask = mid ∓ 1c)

P&L in cents per $1 payout per trade (one market on one day, one leg). Pooled standard errors are clustered by
settlement month, because BTC, ETH and SOL events of the same month share a market path; per coin by event. t in
brackets; no t with fewer than 5 clusters.

| rule | BTC | ETH | SOL | all coins | Trending up | Trending down | trades |
|---|---|---|---|---|---|---|---|
| T0 sell everything (reference) | +1.1 | −0.4 | +1.6 | +0.7 (0.4) | +1.2 | −0.9 | 3,219 |
| T1 market hurdle, both sides | +3.8 | +5.8 | +1.1 | +3.0 (0.8) | +4.4 | −0.5 | 668 |
| T1c edge ≥ 1c, both sides | +15.3 | +12.7 | −0.8 | +6.0 (1.1) | +8.3 | +0.8 | 307 |
| A0 sell every against-trend market (reference) | +2.6 | +5.8 | +1.6 | +3.3 (0.9) | +3.2 | +3.6 | 1,493 |
| A1 against the trend only, edge > 0 | +0.7 | +13.7 | +0.9 | +3.7 (0.9) | +5.2 | +2.0 | 244 |
| A1c against the trend only, edge ≥ 1c | −2.3 | +20.6 | +0.3 | +4.3 (0.7) | +6.7 | +2.5 | 92 |
| B2 against ≥ 1c, with the trend ≥ 2c | +12.5 | +20.4 | −2.3 | +7.5 (1.5) | +9.6 | +3.6 | 201 |
| B3 against ≥ 1c, with the trend ≥ 3c | +11.9 | +24.7 | −4.2 | +7.1 (1.2) | +8.8 | +4.2 | 159 |
| C0 buy every with-trend YES (reference) | −2.0 | +1.7 | −3.0 | −0.9 (−0.4) | −1.7 | +2.2 | 2,399 |
| C1 buy with-trend YES, ask + fee < fair | −1.3 | +3.5 | −6.6 | −1.3 (−0.4) | −2.8 | +2.9 | 508 |
| C1c buy with-trend YES, fair − ask − fee ≥ 1c | −0.2 | −0.7 | −3.6 | −1.7 (−0.4) | −6.2 | +10.8 | 295 |
| D1c T1c sells + C1c buys | +5.9 | +5.6 | −2.0 | +2.2 (0.6) | +1.0 | +5.3 | 602 |
| D2c A1c sells + C1c buys | −0.6 | +2.2 | −2.3 | −0.3 (−0.1) | −4.2 | +7.5 | 387 |
| **E14 edge ≥ 1c, 14 days or less to go** | **+13.0** | **+10.9** | **+13.3** | **+12.6 (8.3)** | **+11.2** | **+15.8** | **116** |
| E7 edge ≥ 1c, 7 days or less to go | +13.1 | +8.1 | +16.0 | +13.0 (5.0) | +12.0 | +16.8 | 49 |

![P&L per trade by rule and trend direction](fig_trend_pnl_by_rule.png)

- **The edge sits in the last two weeks of the month.** T1c (edge ≥ 1c, any expiry) made +6.0c on 307 trades. Its
  116 trades with 14 days or less to go made +12.6c, and its 191 longer-dated trades +1.9c. T1c's worst month,
  May 2026 (−51c), was a single BTC dip sold on 5 May with 27 days to go, which was touched.
- **E14 sold mostly with the trend** (78 of 116 trades), and those made +15.3c. Its sales against the trend made +7.1c.
  Within two weeks of the window end, selling in the trend's direction was not the problem.
- **E14's typical trade:** a market 7.8 days from its window end on average, a YES mid of 20.6c, a smile fair of 17.0c
  and an edge of 2.5c; 6.9% of them resolved YES. 74 were reaches and 42 dips.
- **SOL made little or lost under every hurdle rule without the time limit** (−4.2c to +1.1c), as it did in up months
  for the Stressed rule in PR #2. It made +13.3c under E14.
- **Buying YES with the trend split by direction:** in Trending down, buying dips cheap to the smile made money (C1c
  +10.8c on 77 trades, t 1.0). In Trending up, buying reaches lost (−6.2c on 218 trades). Polymarket prices dips well
  below Deribit's put skew (Step 4), so cheap dips are common, but the up-trend half sank the rule.

### 2. The plan's decision rule

A candidate had to pass all five tests (`trend_decision.csv`):

1. pooled mean above 0 with t ≥ 2;
2. positive for at least two coins;
3. positive in Trending up and in Trending down, each on its own;
4. at least 75 trades in at least 10 settlement months;
5. its premise holds on the five-year BTC and ETH history (Part B).

Among those that pass, it picks the highest daily Sharpe ratio of the all-coins trending-only account.

| rule | pooled t | coins positive | up / down | trades, months | five-year premise | qualifies | Sharpe (trend only) |
|---|---|---|---|---|---|---|---|
| **E14 edge ≥ 1c, 14 days or less** | **8.26** | **3** | **+11.2 / +15.8** | **116, 19** | **holds (narrowly)** | **yes** | **1.80** |
| E7 edge ≥ 1c, 7 days or less | 4.97 | 3 | +12.0 / +16.8 | 49, 12 | fails | no (too few trades) | 1.69 |
| B2 against ≥ 1c, with ≥ 2c | 1.49 | 2 | +9.6 / +3.6 | 201, 22 | holds | no (t) | 0.80 |
| B3 against ≥ 1c, with ≥ 3c | 1.21 | 2 | +8.8 / +4.2 | 159, 22 | holds | no (t) | 0.77 |
| T1c edge ≥ 1c, both sides | 1.15 | 2 | +8.3 / +0.8 | 307, 24 | no condition | no (t) | 0.52 |
| A1 against the trend, edge > 0 | 0.92 | 3 | +5.2 / +2.0 | 244, 20 | holds | no (t) | 0.48 |
| T1 market hurdle, both sides | 0.85 | 3 | +4.4 / −0.5 | 668, 24 | no condition | no | 0.32 |
| A1c against the trend, edge ≥ 1c | 0.67 | 2 | +6.7 / +2.5 | 92, 19 | holds | no (t) | 0.29 |
| D1c sell ≥ 1c + buy C1c | 0.57 | 2 | +1.0 / +5.3 | 602, 25 | fails | no | −0.31 |
| D2c sell against + buy C1c | −0.07 | 1 | −4.2 / +7.5 | 387, 25 | fails | no | −0.47 |
| C1 buy with the trend, ask < fair | −0.43 | 1 | −2.8 / +2.9 | 508, 25 | fails | no | −0.11 |
| C1c buy with the trend, 1c below fair | −0.37 | 0 | −6.2 / +10.8 | 295, 24 | fails | no | −0.51 |

- **The t of 8.3 is flattered.** E14's months were unusually alike: 18 of 19 were positive, so the error clustered by
  month (1.5c) is smaller than the plain one (2.0c, t 6.2). A bootstrap over months gave the same 1.5c, and no
  resample came out at or below zero.
- It was the best of twelve candidates, so read it as "clearly positive in this sample".
- It rests on 19 settlement months of one mostly falling market, and on 8 Trending-down months.
- **The five-year premise for E14 holds by 0.1c.** Over May 2021 to Nov 2026, short-dated trending sales at fair
  earned +6.7c against +6.5c for all trending sales. This test cannot tell E14 from T1c on the longer history.

### 3. The $10,000 accounts

![$10,000 split across the three coins](fig_trend_equity.png)

![Live book per coin](fig_trend_equity_by_coin.png)

All coins, $10,000 split into three $3,333 accounts. "Trend only" trades the rule on trending days and leaves the cash
idle otherwise. "Live book" adds the rule to R3c in Stressed, the rule the live page uses for Stressed.

| book | rule | final | a year | volatility | Sharpe | max drawdown | worst month | average deployed | days traded |
|---|---|---|---|---|---|---|---|---|---|
| trend only | T0 sell everything | $10,265 | +1.3% | 24.3% | 0.18 | −32.3% | Sep 2026, −19.3% | 23% | 303 |
| trend only | T1c edge ≥ 1c | $10,809 | +3.9% | 8.0% | 0.52 | −11.5% | Apr 2025, −3.3% | 2.2% | 137 |
| trend only | A1 against the trend | $10,340 | +1.7% | 3.5% | 0.48 | −4.8% | Aug 2025, −3.6% | 1.9% | 117 |
| trend only | B2 bar raised with the trend | $10,774 | +3.7% | 4.7% | 0.80 | −4.8% | Aug 2025, −1.6% | 1.5% | 104 |
| trend only | C1c buy with the trend | $7,366 | −14.0% | 24.2% | −0.51 | −41.8% | Jul 2026, −6.0% | 1.2% | 138 |
| trend only | **E14** | **$10,666** | **+3.2%** | **1.8%** | **1.80** | **−1.0%** | Apr 2026, −0.2% | 0.5% | 55 |
| live book | R3c in Stressed alone | $13,218 | +14.7% | 9.7% | 1.47 | −6.7% | Aug 2025, −3.1% | 6.2% | 232 |
| live book | **+ E14** | **$14,098** | **+18.4%** | **10.3%** | **1.70** | **−6.8%** | Aug 2025, −2.5% | 6.7% | 270 |
| live book | + T1c | $14,083 | +18.4% | 15.0% | 1.20 | −12.5% | Aug 2025, −6.1% | 8.1% | 337 |
| live book | + B2 | $14,096 | +18.4% | 12.3% | 1.44 | −9.2% | Aug 2025, −4.6% | 7.5% | 312 |
| live book | + A1 | $13,615 | +16.4% | 10.5% | 1.50 | −8.8% | Aug 2025, −7.0% | 8.0% | 326 |
| live book | + C1c | $9,699 | −1.5% | 25.1% | 0.06 | −34.7% | Aug 2025, −7.6% | 7.3% | 353 |

- **How the figures are made:** the accounts run 2.03 years (21 Nov 2024 to 2 Dec 2026), and annual return compounds
  over that span. Volatility and the daily Sharpe ratio (risk-free rate 0) come from daily changes in the account
  value, marked at the Polymarket mid: NO at 1 − mid, YES at mid.
- **A two-year Sharpe ratio is uncertain**: one standard error is about 1 at these levels. The live book's rise from
  1.47 to 1.70 is well inside that. What supports E14 is that it adds return in every coin without adding drawdown.
- **Per coin, live book with E14** (`trend_equity_summary.csv`): BTC $13,350 (Sharpe 1.05, drawdown −13.6%), ETH
  $13,390 (1.52, −5.7%), SOL $15,560 (1.26, −18.2%). Without E14: BTC $12,680, ETH $12,990, SOL $13,980.
- **Buying YES makes the accounts lumpy.** A bought touch pays $1 on a 20c to 30c stake. So the buy rules swing by
  tens of percent within a month, and C0, which buys every with-trend market, lost 99% of its account.
- Sizing (assumption): 1% of the account's marked value per trade, no leverage, no rebalancing. No account hit the
  no-leverage cap except T0 and A0.

## Robustness

- **Halves of the sample** (pooled, c per $1; events settling Dec 2024–Nov 2025, then Dec 2025–Nov 2026):

  | rule | first half | second half |
  |---|---|---|
  | E14 | +11.8 (68 trades) | +13.7 (48 trades) |
  | T1c | +4.4 | +10.1 |
  | B2 | +7.0 | +8.7 |
  | A1 | +4.6 | +2.6 |
  | C1c | +2.3 | −13.6 |

- **Good-smile days only:** E14 +13.1c pooled (BTC +13.5, ETH +8.9, SOL +17.6).
- **Tighter fill, mid ∓ 0.5c:** E14 +9.7c (t 6.3); B2 +6.3c; T1c +3.9c. A tighter fill lets more marginal trades
  through and lowers the average.
- **Smile maturities:** 101 of E14's 116 trades used an interpolated smile maturity. 12 were shorter than the
  shortest expiry fitted that day (extrapolated), and 3 longer.
- **Price freshness:** 103 of E14's trades used Polymarket's 12-hour price points, which are the only history for
  markets before about Sep 2026. Each is still at most 1 hour old at 12:00 UTC.
- **Yearly and by-date ladders:** E14 made no trades on them (they have fair values on Mondays only, and none fell on
  a trending day in a ladder's last two weeks). Other rules' figures for them are in the CSVs and are anecdotal.

## Part B: five years of BTC and ETH (premises)

![Five-year check](fig_trend_history.png)

Touches at Polymarket-style round levels, 1% to 30% from spot, running to month end. Each is sold every day at the
zero-drift reflection price at DVOL (estimate), with no spread, and settled on Binance 1-hour highs and lows.
BTC and ETH pooled, P&L in c per $1, t in brackets, errors clustered by settlement month.

| trending days | May 2021 – Oct 2024 | Nov 2024 – Nov 2026 | whole span |
|---|---|---|---|
| every touch | +7.4 (4.0) | +4.2 (3.4) | +6.5 (4.6) |
| with the trend | +7.6 (2.1) | −0.6 (−0.1) | +5.4 (1.9) |
| against the trend | +7.2 (2.0) | +8.9 (3.0) | +7.7 (2.8) |
| 14 days or less to go | +6.7 (3.5) | +6.6 (7.4) | +6.7 (4.7) |
| more than 14 days to go | +8.0 (3.6) | +2.1 (1.2) | +6.4 (3.6) |
| 7 days or less to go | +3.7 (2.4) | +4.5 (4.1) | +3.9 (3.5) |
| trades (every touch) | 8,513 | 3,158 | 11,671 |

- **Selling touches in trending regimes was profitable before 2024 as well**, at DVOL. DVOL runs above the vol that
  followed, so this mostly measures the volatility premium, not a direction effect.
- **Before Nov 2024, direction did not matter.** In Trending up, reaches sold with the trend made +8.8c and dips sold
  against it +8.2c. The 2021 and 2023–24 rallies did not punish selling reaches at DVOL in trending regimes.
- **Short-dated sales were steady:** +6.7c in both periods. Long-dated ones fell from +8.0c to +2.1c in the
  Polymarket period. So the gap E14 exploits is recent, but its level is not.
- **Calibration** (Polymarket period, Step 3's round-level touches priced both ways): flat DVOL moves the with/against
  split by about 0.6c. With the trend: −1.1c on the smile, −0.5c flat. Against: +8.3c on the smile, +8.8c flat. So
  flat pricing does not drive these conclusions.
- Part B uses its own regime series over the long history. The rules are unchanged, but this series differs from PR
  #1's on 8% of overlapping days, because HAR's rescaling and the DVOL percentile depend on where the history starts.
- SOL is left out, because it has no DVOL.

## What would change on the live page

This applies only if Tim approves E14. This PR leaves `model/monitor.py`, `config/monitor.json`,
`model/regime_core.py` and `site/` untouched.

| regime | best bets today | with E14 |
|---|---|---|
| Stressed | bid − fee − smile fair ≥ 1c (R3c, approved 19 Dec) | unchanged |
| Trending up, Trending down | the older two-hurdle rule (market hurdle plus HAR view hurdle), never backtested | bid − fee − smile fair ≥ 1c **and** at most 14 days to the window end, both sides |
| Calm, Post-shock decay | the older two-hurdle rule | unchanged (not tested here) |

- Days to go = from the pricing time to the market's window end (00:00 ET after the last day of the month for monthly
  ladders).
- **Weekly ladders were not tested.** Every weekly market has 7 days or less to go, so E14 would accept all of them
  that clear the 1c edge. The panel has no weekly ladders, because Polymarket's hourly history starts only around
  Sep 2026. Showing weekly picks as "untested" until a paper record exists would be the cautious reading.
- At the 19 Dec 11:30 UTC run, SOL was Trending down (BTC and ETH were Stressed; PR #2's report). The December window
  ends 1 Jan 05:00 UTC, about 12.7 days after 19 Dec 12:00 UTC. So SOL's December monthly markets would already be
  inside E14's 14 days.

## Method

- **Panel:** `data/derived/pm_panel_band.parquet`, unchanged from PR #2. The YES price at 12:00 UTC is taken as the
  mid. Days after a touch are dropped. Only completed events are traded. The regime is bar D−1's (no look-ahead), and
  regime rules are unchanged.
- **Trend direction:** the regime's. In Trending up, reaches are with the trend and dips against it. In Trending down,
  dips are with the trend and reaches against it. Trending days are never Stressed days, because Stressed is checked
  first.
- **Fills:**
  - Sell YES at bid = mid − 1c: P&L = bid − fee − 1{YES}.
  - Buy YES at ask = mid + 1c: P&L = 1{YES} − ask − fee.
  - Fee = 0.01 × p × (1 − p) at the traded price, for buys and sells alike (the brief's fee; not verified).
  - Mid ∓ 0.5c is the sensitivity.
- **Fair value:** Step 4's local-vol PDE on the day's 08:00 Deribit smile, interpolated to the window end.
- **Statistics:** as in `reports/backtest_v2.md`. Pooled means use errors clustered by settlement month, per-coin means
  by event, and no error is reported with fewer than 5 clusters. Cells under about 10 months are anecdotal.
- **Accounts:** as in PR #2, with YES positions added. A YES share is marked at the mid and pays $1 from the estimated
  touch day, the day after the market's last untouched panel row.
- **Part B:** `model/trend_history.py`. Deribit perpetual daily bars (reported, from May 2019) and DVOL (reported, from
  Mar 2021) drive the regime. Binance spot 1-hour klines (reported, data.binance.vision) give spot at 08:00 UTC and
  settlement. 3 days per coin with a Binance gap were skipped.

## Caveats

1. **Small sample.** E14 rests on 116 trades in 19 settlement months, 73 markets and 55 trading days. Only 8 of those
   months had Trending-down days. One bad month with a few touched sales would move the mean a lot: May 2026 lost
   12.2c per trade.
2. **The longer history does not confirm the time limit.** Before Nov 2024, short-dated sales at DVOL did not beat
   long-dated ones. E14's premise passed by 0.1c.
3. **Selection.** Twelve candidates were run. The decision rule was fixed in advance, but the winner's t is still
   flattered.
4. **Mostly a falling market.** All three coins fell over the sample (BTC −38%, ETH −47%, SOL −73%; reported,
   Binance). Trending-up days were 2,468 of the 3,219 trending market-days, mostly rebounds inside that fall.
5. **Fills are assumed.** There are no historical Polymarket order books. Near expiry, books on far levels can be thin.
   The fee schedule is the brief's.
6. **The $10,000 sizing is an assumption** chosen for readability, not an optimised or recommended stake.
7. **Part B prices at flat DVOL** (an estimate) and has no spread. It tests touch outcomes, not a tradable strategy.

## Files and rerun

    python3 model/trend_history.py                    # Part B: Deribit bars + DVOL, Binance 1h -> reports/trend_hist_*.csv (seconds once cached)
    python3 model/trend_history.py --tables-only      # from data/derived/trend_history_touches.parquet
    python3 model/trend_bt.py                         # Part A: rules, decision, accounts -> reports/trend_*.csv (needs trend_hist_premise.csv)
    python3 model/report_trend.py                     # charts and reports/trend_rules_tables.md

- `model/trend_bt.py`: rules, buy and sell legs, statistics, decision rule, $10,000 accounts with YES and NO positions.
- `model/trend_history.py`: the five-year regime series, touches at flat DVOL, Binance 1-hour settlement, premises.
- `model/report_trend.py`: charts and generated tables. `data_sources/binance.py` gained a 1-hour option.
- `tests/test_trend.py`: trend direction, rule masks, buy and sell P&L, the YES/NO account, the hourly window.
- Outputs:
  - Part A: `trend_by_rule.csv`, `trend_halves.csv`, `trend_good_only.csv`, `trend_by_side.csv`, `trend_decision.csv`,
    `trend_equity_summary.csv`, `trend_equity_daily.csv.gz`.
  - Part B: `trend_hist_splits.csv`, `trend_hist_by_year.csv`, `trend_hist_calibration.csv`, `trend_hist_premise.csv`.

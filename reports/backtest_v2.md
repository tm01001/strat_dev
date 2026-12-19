# Backtest v2: selling crypto one-touch markets, priced on the smile, by vol regime

19 Dec 2026. Coins: BTC, ETH, SOL. Period: trade days 21 Nov 2024 to 30 Nov 2026 (25 settlement months; SOL from
20 Jan 2025, 23 months, because its regime needs a warm-up). December 2026 is left out because it has not settled.

Labels follow the repo convention. **Reported** means a figure as the source published it (Deribit trades, DVOL,
Binance klines, Polymarket prices and resolutions). **Derived** means computed from reported data (smiles, fair values,
P&L). **Estimate** means it rests on an extrapolation or proxy, and is flagged where it occurs.

Every number here comes from the CSVs in `reports/`. `model/report_v2.py` renders all of them into
`backtest_v2_tables.md` and draws the charts.

## Summary

- **The smile is a fair price for these touches, but no better.** Selling every month-end one-touch at the Deribit
  smile's local-vol fair value earned +1.7c to +2.8c per $1 payout over 25 months (BTC, ETH, SOL). That is not
  significant: t is at most 1.7, and the effective sample is 160 to 470 bets.
- **The sample is a bear market.** All three coins fell, BTC by 38%, ETH by 47% and SOL by 73% (reported, Binance).
  Selling reaches made 5c to 7c and selling dips lost 0.7c to 1.5c. With zero-drift pricing, that split is drift,
  not a repeatable premium.
- **Regimes.** The v1 ordering survives with real smiles and month-end expiries: Stressed was positive for every coin
  (+4.8c to +5.1c, t 1.5 to 2.2) and Calm was negative (−0.5c to −2.4c). The other regimes rest on 2 to 16 months.
  The regime rules were not changed.
- **v1's flat-DVOL pricing overstated the premium by about 1c per $1** for BTC and ETH, because DVOL runs 2.4 to 2.9
  vol points above the smile's 30-day ATM vol. Against flat ATM vol, the smile adds 0.4c to 1.2c, mostly on far dips.
- **Polymarket monthly ladders trade close to the smile on average** (mid − fair: −0.3c BTC, −0.3c ETH, 0.0c SOL).
  - Polymarket prices much less of Deribit's put skew: dips within 20% of spot are 0.7c to 2.7c cheaper on
    Polymarket (11 of 12 cells have t below −2).
  - Reaches 15% or more away are 0.3c to 0.5c richer (longshot pricing).
- **Selling every Polymarket monthly market at mid − 1c lost money:** −2.7c (BTC), −1.3c (ETH), −0.1c (SOL) per $1.
  None of these is significant.
- **Selling only where the Polymarket bid, net of fee, exceeded the smile fair value made money:**
  +5.0c (BTC, t 1.95), +6.3c (ETH, t 2.3) and +1.1c (SOL, t 0.4), on about 1,000 to 1,500 trades over 23 to 25
  months.
  - The filter improved P&L within the same side and at similar distance in 5 of 6 coin-side cells.
  - In this sample, Deribit's directional skew was closer to the outcome than Polymarket's more symmetric pricing.
- **Practical reading.** Use the smile as the hurdle (the market hurdle in CLAUDE.md), sell only where Polymarket is
  rich against it, and favour Stressed over Calm regimes. Expect long losing stretches (the worst months lose 15c to
  30c per $1). Re-test once the sample includes a rising market.


## Findings

### Model backtest (Step 3): one-touches sold at the smile's local-vol fair value, settled on Binance

This is a test of the model: if you could sell every touch at the smile's fair value, did realised touches cost less
than that fair value? It assumes you can trade at fair value, with no spread. Real Polymarket prices come in Step 4.

1. **Selling at fair value earned a little, and the result is not significant.** The mean P&L was +1.7c to +2.8c per $1
   payout, across all coins and both level sets, against a mean premium of 17c to 35c. No headline figure reaches
   t = 1.7. The worst month (January 2026 in five of the six rows) lost 16c to 28c per $1 on the average touch sold.

   | coin | levels | trades | settlement months | ESS | P&L c/$1 | se | t | hit % | premium c | worst month (c) |
   |---|---|---|---|---|---|---|---|---|---|---|
   | BTC | ±10%, ±15% | 2,960 | 25 | 162 | +2.00 | 2.66 | 0.75 | 14.8 | 16.9 | 2026-01 (−28.4) |
   | BTC | round ($5k) | 7,692 | 25 | 464 | +2.32 | 1.38 | 1.68 | 17.9 | 20.3 | 2026-08 (−16.2) |
   | ETH | ±10%, ±15% | 2,960 | 25 | 390 | +1.68 | 2.09 | 0.81 | 27.7 | 29.6 | 2026-01 (−27.7) |
   | ETH | round | 8,004 | 25 | 471 | +2.69 | 1.66 | 1.62 | 26.6 | 29.4 | 2026-01 (−24.0) |
   | SOL | ±10%, ±15% | 2,720 | 23 | 320 | +2.24 | 2.43 | 0.92 | 31.7 | 34.1 | 2026-01 (−26.2) |
   | SOL | round ($10) | 5,176 | 23 | 414 | +2.79 | 1.91 | 1.46 | 31.6 | 34.5 | 2026-01 (−20.8) |

   ESS is the effective sample size after clustering by settlement month. The ~3,000 to 8,000 touches are worth
   160 to 470 independent bets, because every touch in a month shares the same price path.

2. **All the edge came from selling reaches, in a falling market. Read it as drift, not as a premium.**
   - Selling reaches (all levels and regimes) made +5.2c (BTC), +6.2c (ETH) and +6.7c (SOL) per $1.
   - Selling dips lost 0.7c, 1.3c and 1.5c per $1.
   - Over the sample, BTC fell 38% ($96.9k to $59.7k), ETH 47% and SOL 73% (Binance, 08:00 UTC; reported).
     12, 16 and 13 of the 24, 24 and 22 months closed lower.
   - The pricer assumes zero drift. Realised vol was close to implied vol: 42.8% realised vs 41.8% mean smile ATM
     (BTC), 66.6% vs 60.9% (ETH), 73.7% vs 70.3% (SOL); realised is from daily 08:00 closes (derived).
   - So the reach/dip split comes from the market's direction, not from mispriced vol. A rising-market sample would
     likely reverse it. Do not conclude "reaches are rich" from this sample.

3. **By regime, Stressed is the best-supported regime to sell in, and Calm the worst.** The regime for trade day D is
   bar D−1's, which closes at D 08:00 UTC, so there is no look-ahead. Mean P&L, c per $1, on ±10% and ±15% touches:

   | regime | BTC | ETH | SOL | months (BTC/ETH/SOL) | comment |
   |---|---|---|---|---|---|
   | Calm | −1.05 (t −0.3) | −2.44 (t −0.6) | −0.49 (t −0.1) | 23 / 19 / 15 | negative for every coin and level set except BTC and ETH round (+0.9, +0.1) |
   | Stressed | +5.14 (t 1.5) | +4.76 (t 1.6) | +5.11 (t 2.2) | 22 / 23 / 23 | positive for every coin and level set; round levels t 2.0 / 2.0 / 2.3 |
   | Post-shock decay | +6.71 (t 1.3) | +8.77 (t 3.8) | +14.59 (n/a) | 7 / 6 / 2 | best, but too few months to rely on |
   | Trending up | +5.20 (t 3.0) | +1.65 (t 0.7) | +2.98 (t 0.9) | 10 / 16 / 13 | positive; BTC and ETH from the dip side |
   | Trending down | +11.40 (n/a) | +0.20 (t 0.1) | −6.87 (t −1.3) | 4 / 10 / 12 | inconsistent across coins |

   - The Stressed-over-Calm ordering matches the v1 regime story (sell after vol has risen, not into calm).
   - The gap is 6c (BTC), 7c (ETH) and 6c (SOL) per $1. With 15 to 23 settlement months per cell, none of the
     Calm figures is distinguishable from zero.
   - n/a: fewer than 5 settlement months, so no standard error is reported. Cells with fewer than about 10 months
     are anecdotal, because clustered standard errors need many clusters.
   - The regime rules were not changed: v1's BTC rules apply to every coin.

4. **On good-smile days only, the results hold.** For BTC and ETH, dropping thin days moves the headline figures by
   0.3c or less, and the regime cells by up to 1c without changing sign. For SOL, only 38% of days are good:
   - Stressed improves to +7.1c (t 3.2) and Calm falls to −3.0c.
   - SOL Trending down falls to −15.1c, on 7 months.

   See `v2_by_regime_good_only.csv`.

5. **Smile versus flat vol.** The v1 method priced every touch at one flat vol, the regime implied (DVOL).
   - **Smile vs DVOL flat price:** for BTC and ETH the smile price is 0.5c to 1.5c below the DVOL flat price
     (−0.9c BTC, −1.5c ETH on ±10% and ±15%). DVOL ran 2.4 and 2.9 vol points above the smile's 30-day ATM vol
     (correlation 0.98 and 0.97; `data_step2.csv`).
     - So v1 overstated the premium a seller collects by about a cent per $1.
     - For SOL the regime implied is the smile's own ATM vol, so the two prices agree (+0.1c).
   - **Smile vs flat ATM vol at the same maturity:** the smile price is higher by 0.4c to 1.2c on average.
     - Almost all of that is in the wings (`fig_smile_minus_flat.png`).
     - Dips 15% to 30% away are 1c to 3c dearer on the smile (put skew; least for SOL).
     - Reaches 20% to 30% away are 0.3c to 1.2c dearer.
     - Levels within 10% of spot differ by less than 0.8c either way.
   - Pricing far dips at flat ATM vol therefore undercharges for them. That matches the dip-side losses above.

6. **By days to expiry, P&L peaks for sales 1 to 3 weeks before month end** (`fig_pnl_by_dte.png`).
   - Round levels, 7–14 days: BTC +3.9c (t 2.7), ETH +5.9c (t 3.1), SOL +4.2c (t 1.6).
   - SOL peaks a week earlier, at 14–21 days: +5.3c (t 2.0).
   - P&L is near zero in the last 3 days, where premiums are small, and for 21 to 31 days, where the month's big move
     is still ahead.
   - ETH ±10% and ±15% touches sold with 21 to 31 days left lost 3.5c.

7. **By distance, reach P&L falls steadily as the level moves away from spot; dips are flat to negative.**
   - BTC reaches: +11.4c at 0–5% from spot, falling to +1.5c at 20–30% (`fig_pnl_by_distance.png`).
   - Near-the-money reaches carry the drift effect most strongly.
   - Far BTC dips (20–30%) are the one dip bucket with a positive, tight result: +1.7c, t 2.4, ESS 236.


### Polymarket (Step 4): real ladder prices, sold at mid minus a half-spread, settled on the actual resolution

The Polymarket YES price is observed daily at 12:00 UTC. Markets whose level was already touched are dropped from that
day on. Only events whose whole window has passed are traded: 21 Nov 2024 to 30 Nov 2026.

8. **Selling everything at mid − 1c lost money on monthly ladders. None of it is significant.**

   | coin | trades | events | ESS | P&L c/$1 | se | t | resolved YES % | mean mid c | P&L at mid − 0.5c |
   |---|---|---|---|---|---|---|---|---|---|
   | BTC | 5,658 | 24 | 247 | −2.65 | 2.14 | −1.24 | 21.2 | 19.7 | −1.90 |
   | ETH | 5,606 | 25 | 260 | −1.34 | 2.04 | −0.66 | 19.5 | 19.3 | −0.76 |
   | SOL | 5,065 | 26 | 217 | −0.11 | 2.28 | −0.05 | 18.7 | 19.7 | +0.23 |

   - By regime, the Step 3 pattern partly carries over. Stressed was +2.6c (ETH) and +3.0c (SOL), but −2.7c for BTC.
     Calm was negative for every coin: −3.3c, −5.9c and −7.1c.
   - ETH Post-shock decay made +6.8c (t 3.4), but on 6 events only.
   - Yearly and by-date ladders have one completed event each per coin (SOL has no by-date ladder), so their results
     are anecdotes:
     - 2025 yearly: BTC +11.5c, ETH +3.4c, SOL "before 2026" −10.6c.
     - "By March 31" 2025: BTC +11.7c, ETH +7.7c.

9. **Polymarket against the smile: close on average, with a skew gap.** Mid minus smile fair, in cents, monthly ladders
   (`pm_rich_by_distance.csv`, `fig_pm_rich_by_distance.png`):

   | distance from spot | BTC reach | BTC dip | ETH reach | ETH dip | SOL reach | SOL dip |
   |---|---|---|---|---|---|---|
   | 0–5% | −1.27 | −1.96 | −0.62 | −1.58 | −0.46 | −1.82 |
   | 5–10% | −0.15 | −2.66 | −0.46 | −2.19 | +0.41 | −1.64 |
   | 10–15% | +0.29 | −1.73 | −0.27 | −2.33 | +0.82 | −1.38 |
   | 15–20% | +0.36 | −0.66 | +0.27 | −2.07 | +0.46 | −1.41 |
   | 20–30% | +0.48 | −0.15 | +0.43 | −0.91 | +0.49 | −0.81 |
   | >30% | +0.37 | +0.13 | +0.30 | −0.08 | +0.29 | +0.22 |
   | all levels (mean mid 11–12c) | −0.27 (t −2.1) | | −0.27 (t −2.2) | | +0.01 (t 0.1) | |

   - **Dips.** Polymarket prices dips well below Deribit's put skew; most cells within 20% of spot have t below −2.
     In this sample, dips resolved YES more often than either price implied. Example, BTC dips 5–10% away:
     Polymarket 30.3c, smile 33.0c, realised 41.3%. So the smile was the better forecast.
   - **Reaches.** Reaches 15% or more away are slightly rich on Polymarket (SOL from 10%). Near-the-money reaches are
     slightly cheap.
   - **Far markets.** Markets more than 30% away (mids 0.7c to 2.4c) are 0.1c to 0.4c rich, except ETH dips.
   - **By regime.** Polymarket was below the smile in Calm for BTC (−0.5c, t −4.0) and ETH (−0.6c, t −3.4). It was
     at fair in Stressed (+0.1c, +0.1c, +0.3c). SOL was at fair in both.
   - **Yearly and by-date ladders** were rich against the smile by 2.4c to 3.4c (yearly) and 1.0c to 2.8c (by-date).
     That rests on two yearly events and at most one by-date event per coin.
   - **Calibration** (`fig_pm_calibration.png`, `pm_calibration_monthly.csv`): on monthly ladders, Polymarket mid,
     smile fair and realised YES rate agree within about 1c up to 20c. Above 20c, both prices sit 0.5c to 4.6c above
     the realised rate. Realised rates are noisy, with few independent months.

10. **Selling only when Polymarket is rich against the smile turned losses into gains for BTC and ETH.** The filter
    sells when bid − fee > smile fair; bid = mid − 1c.

    | coin | trades (share) | events | ESS | P&L c/$1 | se | t | resolved YES % | unfiltered P&L, same days with a fair value |
    |---|---|---|---|---|---|---|---|---|
    | BTC | 1,109 (21%) | 23 | 121 | +5.03 | 2.58 | 1.95 | 12.6 | −1.98 |
    | ETH | 1,005 (18%) | 24 | 100 | +6.32 | 2.78 | 2.28 | 12.9 | −0.88 |
    | SOL | 1,552 (32%) | 25 | 102 | +1.11 | 3.20 | 0.35 | 17.5 | +0.05 |

    The average edge over fair on the filtered trades was only 1.2c to 1.5c, so most of the gain is outcome.
    Within each side, at similar median distances, the filter still separated winners from losers:

    | coin | reaches: rich / not rich | dips: rich / not rich |
    |---|---|---|
    | BTC | +8.95 (t 4.5) / +0.60 | −4.87 / −7.26 |
    | ETH | +8.64 (t 3.5) / +0.90 | −2.21 / −5.73 |
    | SOL | +0.25 / +2.83 | +2.25 / −3.83 |

    - The filter helped in 5 of 6 cells; SOL reaches are the exception.
    - Combined with regime: rich-only in Stressed made +3.8c (BTC), +7.8c (ETH, t 3.9) and +5.4c (SOL, t 2.5).
      Rich-only in Calm made +7.3c (BTC, t 3.1), +2.1c (ETH) and −10.7c (SOL).
    - The filter works by importing Deribit's skew, which leaned the right way in a falling market. A rising market
      is the test it has not yet faced.

11. **Polymarket resolution matches Binance.** Each resolution was compared with a touch computed from Binance 1-minute
    highs and lows over the market's window. They agreed on all 1,437 markets checked, so Binance 1-minute data is a
    sound settlement proxy.

## Method

### Data (all reported, read-only public endpoints, cached under `data/raw/`)

| source | what | host | coverage |
|---|---|---|---|
| Deribit `public/get_instruments` (expired=true) | option and perp instruments; SOL options are under currency USDC, prefix `SOL_USDC-` | www.deribit.com | all |
| Deribit `public/get_last_trades_by_currency_and_time` (include_old=true) | option trades: instrument, time, price, amount, iv, index price | history.deribit.com | from 21 Nov 2024 for BTC, ETH and SOL_USDC |
| Deribit `public/get_tradingview_chart_data` (1D) | perpetual daily bars (regime input) | www.deribit.com | Jul 2023 – 17 Dec 2026 |
| Deribit `public/get_volatility_index_data` (1D) | BTC and ETH DVOL | www.deribit.com | Aug 2023 – 17 Dec 2026 |
| data.binance.vision monthly and daily zips | BTCUSDT, ETHUSDT, SOLUSDT 1-minute klines (settlement) | data.binance.vision | Sep 2023 – 17 Dec 2026, no missing minutes, SHA-256 checked |
| Polymarket Gamma `/public-search`, `/events` | "What price will Bitcoin/Ethereum/Solana hit" events and markets, token ids, resolution | gamma-api.polymarket.com | events ending from Nov 2024 (run with `--start 2024-11-01`) |
| Polymarket data-api `/v2/prices-history` | YES-token price history | data-api.polymarket.com | per market |

Notes on the data:
- www.deribit.com returned no option trades for time-range queries (old or recent), so all trades come from
  history.deribit.com.
- The free history starts on 21 Nov 2024. That gives 757 smile days, just over the two years asked for BTC and ETH.
  Anything earlier needs a paid source such as Tardis.dev, which was not used.
- v1's hand-transcribed perp bars match the API exactly. Its DVOL differs on 1 ETH day and 2 BTC days.

### Step 1: daily smiles (`model/smiles.py`, derived)

1. **Trades.** For each day, take trades between 06:00 and 10:00 UTC around the 08:00 snapshot. If too few strikes,
   widen to 00:00–10:00, then to the whole day.
   - BTC and ETH: always 06–10.
   - SOL: 06–10 on 620 days, 00–10 on 114, the whole day on 23.
   - The window runs past 08:00, so smiles may use up to 2 hours of later trades, or up to 16 hours on the 23 SOL
     whole-day days. The touch itself is struck at the Binance 08:00 price.
2. **Forward.** Deribit trades carry no underlying price. The forward is implied from each trade's price and iv:
   inverse options are quoted as Black USD price / F; SOL is quoted in USDC. Take the amount-weighted median over the
   40 largest near-the-money trades.
3. **Filters.**
   - Drop deep in-the-money trades (|delta| > 0.8) and sub-tick premiums.
   - Drop per-strike outliers (more than max(5 vol points, 3 MAD) from the strike median).
   - Aggregate the remaining trades to an amount-weighted iv per strike.
4. **SVI fit per expiry.** Fit expiries of 2 days or more.
   - Objective: lv_touch's, including the no-butterfly penalty and Lee wing bounds.
   - Solver: bounded least squares, warm-started from the previous day.
   - With 5 or more strikes, fit full SVI. With 3 or 4, fit a reduced SVI (m = 0, sigma fixed).
   - Refit once without points whose residual exceeds max(3, 4·RMSE).
5. **Day quality.** Judged on full fits for expiries of 3 to 120 days.
   - **good:** at least 2 fits with RMSE ≤ 2.5 vol points, and the expiry nearest 30 days covers standardised
     moneyness −1 to +1.
   - **thin:** at least one usable fit of 60 days or less.
   - **unusable:** otherwise.
6. **Interpolation in maturity.**
   - Total variance is interpolated linearly in maturity at fixed log-moneyness, with a cumulative max so there is no
     calendar arbitrage.
   - Outside the fitted range, the nearest slice's vol is held flat. These maturities are labelled
     `extrapolated-short/long` (estimate).
   - The slice at the touch's maturity is refit as an SVI for the pricer.

| coin | days | good | thin | unusable | expiries/day | strikes/expiry | median RMSE (vol pts) | p90 RMSE | butterfly-free | reduced fits | ATM30 extrapolated days |
|---|---|---|---|---|---|---|---|---|---|---|---|
| BTC | 757 | 710 | 47 | 0 | 10 | 18 | 0.49 | 1.29 | 95% | 1.9% | 1 |
| ETH | 757 | 666 | 91 | 0 | 9 | 14 | 0.55 | 1.63 | 96% | 4.4% | 6 |
| SOL | 757 | 288 | 468 | 1 (5 Dec 2026) | 4 | 8 | 1.17 | 3.32 | 97% | 11.2% | 152 |

Days flagged thin or unusable are listed in `smile_days_not_good.csv`; ATM30 is plotted in `fig_smile_atm30.png`.
For SOL the smile is thin on most days. On 152 days its 30-day ATM vol is extrapolated, because no expiry spans
30 days. Treat SOL smile prices as estimates.

### Step 2: settlement and regime inputs

- **Settlement.** Touches settle on Binance spot 1-minute highs and lows (reported). Polymarket's rules for these
  markets use the same source. For example, the monthly BTC rule (reported, Gamma event description) resolves YES "if
  any Binance 1 minute candle for BTC/USDT during the month ... has a final High price equal to or greater than the
  price specified", from 00:00 ET on the 1st to 11:59 PM ET on the last day. Step 4 checks the agreement against the
  actual resolutions.
- **Regime inputs.** Deribit perpetual daily bars, which open at 08:00 UTC, feed `regime_core.features()`.
  - BTC and ETH implied vol: DVOL (1D close).
  - SOL implied vol: the 30-day ATM vol from the Step 1 smiles. This replaces v1's ETH-DVOL proxy and has no DVOL
    premium of 2–3 points, so SOL regimes based on VRP thresholds are not exactly comparable with BTC and ETH.

### Step 3: regime backtest v2 (`model/backtest_v2.py`, derived)

- **Trades.** Each trade day D, at 08:00 UTC, sell one-touches that run to 23:59:59 ET on the last day of D's month.
  The expiry is DST-aware: 04:59:59 or 03:59:59 UTC on the 1st.
- **Level sets.**
  - (a) Spot ±10% and ±15%.
  - (b) Round levels between 1% and 30% from spot.
    - BTC: every $5k ($2.5k below $60k).
    - ETH: $100 below $2.5k, $200 below $5k, $500 above.
    - SOL: $10 ($5 below $50).
- **Fair value.** The lv_touch Crank–Nicolson PDE on that day's interpolated slice, with Dupire local vol from the
  smile.
  - Grid: 250 space points, 24 time steps per day, at most 1,000 steps; validated against the reflection formula in the
    tests.
  - Zero drift; spot is the Binance 08:00 price.
  - Kept for comparison: the flat-vol price at the regime implied (the v1 method), and the flat-vol price at the
    smile's ATM vol for the same maturity.
- **P&L per $1 payout.** q − 0.01·q·(1−q) − 1{touched}. The middle term is Polymarket's taker fee at price q.
- **Skipped.** Days with an unusable smile (1, SOL), with no regime (61, SOL warm-up), or whose month has not settled
  (15–17, December 2026).
- **Statistics.** Means and standard errors clustered by settlement month. ESS = N × naive variance / clustered
  variance, capped at N. Breakdowns are by regime, level, distance, days to expiry and side.


### Step 4: Polymarket (`model/polymarket_bt.py`, `data_sources/polymarket.py`)

- **Discovery.** Monthly and yearly ladders are found through Gamma: slug candidates, plus `/public-search` for
  "What price will Bitcoin/Ethereum/Solana hit" and for each month. Titles are classified with strict patterns,
  because weekly and daily ladders also contain month names. Slugs are irregular (e.g. `...-in-october-985`).
  - Found: 1,870 markets in 78 monthly events (BTC 25, ETH 26, SOL 27), 6 yearly events (2025 and "before 2027" for
    BTC and ETH; "before 2026" and "before 2027" for SOL) and 2 "by March 31" 2025 ladders (BTC, ETH).
  - Not found: the BTC March 2025, BTC December 2025 and ETH March 2025 monthlies.
  - Ladders grew from about 10–20 markets a month in 2025 to 35–57 in late 2026.
- **Windows.**
  - Monthly: 00:00 ET on the 1st to 23:59:59 ET on the last day.
  - Yearly: 1 Jan to 31 Dec, 23:59:59 ET.
  - By-date: event start to 23:59:59 ET on the date.
  - A market added after its event started counts from its own start date.
- **Price history.** The CLOB endpoint `/prices-history` is retired (HTTP 410). data-api.polymarket.com
  `/v2/prices-history` replaces it.
  - What worked: `tokenId` with `start` and `end` in epoch seconds (span at most 15 days, so it is chunked) and
    `bucketSeconds=3600` gives hourly points. That covers 463 markets, roughly September 2026 onward.
  - For older markets only `interval=max` returns data, as 12-hour points at 00:00 and 12:00 UTC (1,382 markets).
  - 25 markets have no history.
  - Points are point-in-time: the 12-hour series equals the hourly series at the same timestamps.
- **Panel.** Daily at 12:00 UTC: 60,417 market-days, 5,122 of them from hourly histories.
  - The price must be at most 1 hour old and is treated as the mid.
  - 12:00 is the latest daily time with a fresh price for every market. A first run at 08:00 used the 8-hour-old
    00:00 point. That made near-the-money markets look 2c to 3c cheaper than they were, from stale prices meeting fresh
    spot, and was discarded.
  - Inputs known by 12:00: Binance spot at 12:00, the day's smile (trades 06–10 UTC) and the regime of bar D−1.
- **Trades.** Sell YES (buy NO) at mid − 0.5c or mid − 1c, pay the 0.01·p·(1−p) fee, and settle on Polymarket's
  actual resolution. Clustered by event.
  - Only events whose window has fully passed are traded. In an unfinished event the only resolved markets are the
    ones already touched, which would bias P&L down.
- **Fair value.** The Step 3 PDE on the day's smile, at the market's own window end.
  - Monthly ladders: every day. Yearly and by-date ladders: Mondays only, to bound compute.
  - Rich means mid − fair > 0. The rich-only strategy sells when bid − fee > fair.

## Caveats

1. **Two years, one market direction.** The free Deribit history begins 21 Nov 2024, and all three coins fell sharply
   over the sample. Reach-versus-dip results mostly reflect that drift. The regime split rests on 2 to 23 settlement
   months per cell.
2. **The pricer uses zero drift and a fixed smile shape.** Local vol is built from one slice, w(k, t) = (t/T)·w_T(k),
   so it ignores how skew changes with maturity inside the window. Funding and basis are ignored.
3. **Smile timing.** Smiles use trades up to 10:00 UTC (up to 24:00 on 23 SOL days), while the touch is struck at the
   08:00 Binance price. That is a small look-ahead in smile shape, not in the spot level.
4. **SOL smiles are thin** (62% of days thin; 11% reduced fits). Its 30-day ATM vol is extrapolated on 152 days
   (estimate). SOL fair values and SOL regimes are less reliable than BTC and ETH.
5. **Venue basis.** Deribit options are on Deribit's index. Settlement uses Binance USDT spot, as Polymarket does. The
   USDT/USD basis and the Deribit index vs Binance basis are ignored. They are small next to the touch distances
   tested.
6. **Step 3 is a model test, not a tradable P&L.** It assumes selling at fair value with only the taker fee as cost.
   Real fills depend on Polymarket's book, which Step 4 addresses with mid minus a half-spread.
7. **Fee model.** The 0.01·p·(1−p) taker fee is the one specified for this study. Polymarket's actual fee schedule
   for a given market may differ.
8. **Polymarket prices are history points, not order books.** The mid is the price-history value. The 0.5c and 1c
   half-spreads are assumptions, and real spreads on far-out markets can be wider than the price itself. Sizes are
   not modelled. Hourly history exists only from about September 2026. Before that the panel relies on the 12:00 UTC
   point of 12-hour histories.
9. **Coverage gaps.** Three monthly events were not found (BTC Mar 2025, BTC Dec 2025, ETH Mar 2025). Yearly and
   by-date ladders have one completed event per coin (no by-date ladder for SOL). They inform the rich/cheap
   comparison only descriptively.
10. **The rich-only filter was chosen before looking at results,** as the market hurdle from the project brief.
    Still, it is one specification tested on one market direction, with t-statistics around 2. Treat it as a
    hypothesis for live monitoring, not a proven edge.

## Files

- `reports/v2_by_regime.csv`, `v2_by_regime_good_only.csv`, `v2_by_regime_side.csv`, `v2_by_level_pct.csv`,
  `v2_by_distance_round.csv`, `v2_by_dte.csv`: Step 3 tables.
- `reports/pm_pnl_by_regime.csv`, `pm_pnl_with_fair.csv`, `pm_pnl_rich_only.csv`, `pm_pnl_by_distance.csv`,
  `pm_rich_by_regime.csv`, `pm_rich_by_distance.csv`, `pm_calibration_monthly.csv`: Step 4 tables.
- `reports/smile_coverage.csv`, `smile_days.csv`, `smile_days_not_good.csv`, `data_step2.csv`: data coverage.
- `reports/step0_reproduce.md`: Step 0 reproduction check.
- Charts: `fig_regime_pnl.png`, `fig_cum_pnl.png`, `fig_pnl_by_distance.png`, `fig_pnl_by_dte.png`,
  `fig_smile_minus_flat.png`, `fig_smile_atm30.png`, `fig_pm_rich_by_distance.png`, `fig_pm_calibration.png`.
- Row-level data: `data/derived/<COIN>_touches_v2.parquet` (every touch priced and settled),
  `<COIN>_regimes_v2.parquet`, `pm_markets.parquet`, `pm_panel.parquet`, `pm_trades.parquet`.
- Smiles: `data/smiles/<COIN>.parquet` (one row per day and expiry, with fit parameters and quality flags),
  `<COIN>_points.parquet` (strike points used).

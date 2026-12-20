# Risk caps on the live rules

19 Dec 2026. Asked by Tim: test caps on the live book (R3c in Stressed + E14 in Trending up / down), suggest the best
one, and give the Sharpe ratio for 3% per daily signal with and without caps. The plan (grid, statistics, decision
rule) was committed before anything was run: [`caps_spec.md`](caps_spec.md). Everything here is **derived** from
Polymarket mids at 12:00 UTC and Deribit smiles. All tables: [`caps_tables.md`](caps_tables.md).

**What "3%" means here.** As in every earlier backtest, the all-coins account is three $3,333 accounts, one per coin,
and a stake is a share of that coin's account. So 3% per signal is a $100 bet at the start (1% of the whole $10,000),
and a 10% market cap is $333.

## Answer

**3% per daily signal, all coins, $10,000:**

| setting at 3% | final | annual return | Sharpe | max drawdown | worst month | worst single coin drawdown |
|---|---|---|---|---|---|---|
| uncapped | $22,070 | +47.7% | 1.41 | −21.4% | Aug 2025, −9.1% | −48.5% (SOL) |
| **no market above 10% of the coin's account** | **$19,070** | **+37.4%** | **1.48** | **−13.9%** | Aug 2025, −4.5% | −27.9% |
| book ≤ 50% of the coin's account | $18,130 | +34.0% | 1.27 | −17.2% | Aug 2025, −7.0% | −38.6% |
| add again only if the edge grew ≥ 1c | $14,590 | +20.4% | 1.27 | −12.8% | Aug 2025, −6.2% | −27.7% |
| coin and direction ≤ 25% | $15,960 | +25.9% | 1.11 | −15.6% | Aug 2025, −6.0% | −34.4% |
| book ≤ 30% | $14,820 | +21.4% | 1.00 | −17.5% | Sep 2026, −7.1% | −34.7% |
| one entry per market | $12,360 | +11.0% | 0.82 | −13.2% | Aug 2025, −5.2% | −30.7% |
| coin and direction ≤ 10% | $11,350 | +6.4% | 0.50 | −14.0% | Sep 2026, −4.6% | −28.8% |
| *for reference: 1% uncapped* | $14,100 | +18.4% | 1.70 | −6.8% | Aug 2025, −2.5% | −18.2% (SOL) |

- **The one cap worth having is a cap per market.** With no market above 10% of the coin's account (about three
  daily stakes at 3%), Sharpe goes up from 1.41 to 1.48, the drawdown falls from −21% to −14%, the worst month halves,
  and the worst single coin (SOL) falls 28% instead of 49%. It costs about 10 points of annual return (+37% instead
  of +48%). Of the 3% variants that stay inside a 15% drawdown, it makes the most.
- **Caps per coin and direction, and caps on the whole book, make things worse.** We expected the coin-direction cap
  to be the one that saved SOL. It does cut the drawdown, but it cuts the profit even more. At 3% with a 10%
  coin-direction cap, the bets it kept made 4c per $1 staked, while the bets it blocked would have made 14c. The
  reason: once a coin's reach (or dip) side is loaded, most new signals are more days on markets that have survived
  untouched and are near their end, which are the best bets in the book. A per-market cap cuts bets that earn about
  average (blocked 9.6c, kept 10.4c), so it removes the concentration without removing the edge.
- **One entry per market is the worst way to cap.** It keeps the first, weakest entry in each market and drops the
  later, better ones (Sharpe 0.82).
- **The plan's rule picked 1% uncapped for both drawdown budgets** (Sharpe 1.70, +18% a year, −6.8% drawdown). That
  rule ranks by Sharpe, and here Sharpe always falls as the stake grows: the no-leverage cap binds more often and
  losses compound. So the rule can only ever pick the smallest stake. It doesn't say which cap to use if you trade at
  3%. Among the 18 variants at 3% (Tim's preference), the per-market cap is best.
- **5% and 7% are not worth it.** 5% with the market cap stays inside a 25% budget (Sharpe 1.26, −19.8%), but 3% with
  the same cap makes about the same return (+37% vs +40%) with less drawdown. No 7% variant passes either budget:
  the BTC account goes near ruin in every one of the better ones.
- **Quarter Kelly is no better than a flat 1%** (best: Sharpe 1.48, +17.5% a year, with the market cap).

**Suggestion:** if a 15% drawdown in this sample is acceptable, use **3% per daily signal with no market above 10% of
the coin's account**. If not, stay at 1% with no caps. Expect the real drawdowns to be larger than these
(see caveats).

## 1. Charts

![3% per daily signal: uncapped vs capped](fig_caps_3pct.png)

![Each cap on its own at 3%, 5% and 7%](fig_caps_sharpe.png)

![All 270 variants: return against drawdown](fig_caps_frontier.png)

3% with the market cap sits on the top-left edge of the cloud: no variant with a smaller drawdown makes more.

![Per coin, 3% uncapped vs 3% with the market cap](fig_caps_by_coin.png)

## 2. How it was run

- Everything except the sizing is the live-book backtest of PR #2/#3 and `reports/stakes.md`. Monthly ladders,
  Nov 2024 – Nov 2026, bid = mid − 1c, fee 0.01·p·(1−p), marks at the 12:00 UTC mid, touched markets worth 0 from the
  day after their last untouched day (estimate). No leverage.
- **Grid (270 variants)**: bet size flat 1%, 3%, 5%, 7% or quarter Kelly × entry rule (every signal day; add again
  only if the edge is ≥ 1c above the last entry's; first signal only) × market cap (none, 10%) × coin-direction cap
  (none, 25%, 10%) × book cap (none, 50%, 30%). Caps are shares of the coin's account, marked. They only stop new bets:
  nothing is sold to get under one.
- **Exposure** = marked value of open NO positions + today's spending. A position can still grow past its cap after
  it is bought, as the touch odds fall and NO gains value. The largest single position at 3% with the market cap
  reached 20–26% of a coin's account that way.
- **Quarter Kelly**: target per market = 0.25 × edge / (bid − fee) of the account, taking the smile fair as the true
  probability. Buy up to the target on days the entry rule allows.
- **Decision rule (fixed before running)**: eligible if the all-coins drawdown stays within the budget (15% or 25%),
  no account is near ruin (all-coins or any single coin), and the return is positive in both halves. Then take the
  highest Sharpe, with ties within 0.05 going to the simpler rule. 134 variants were eligible at 15% and 184 at 25%.
  Both picks were 1% uncapped.

## 3. Robustness of the suggestion (3% + market cap)

- **Neighbours** (one setting moved one level): 1% + market cap 1.69, 5% + market cap 1.26, edge-step entry 1.28, no
  market cap 1.41, plus a 25% coin-direction cap 1.21, plus a 50% book cap 1.39. Every move lowers the Sharpe, and
  none goes near ruin.
- **Halves**: +47% a year in Dec 2024 – Nov 2025 and +29% in Dec 2025 – Nov 2026 (uncapped: +66% and +31%).
- **Per coin ($10,000 each)**: the cap helps BTC (Sharpe 0.88 → 1.07, drawdown −40% → −27%) and SOL (1.17 → 1.23,
  −49% → −28%) but hurts ETH (1.44 → 1.08, drawdown unchanged at −17%). Two of three coins improve; this is not a
  free lunch on every coin.
- The 10% level was the only market-cap level tested. Other levels (6%, 15%) might do better or worse. Trying them now
  would be fitting to this sample.

## 4. Caveats

1. **Choosing from 270 variants on one two-year path is optimistic.** The suggestion was picked after looking at the
   3% results, not by the plan's rule. Caps don't change any bet's edge, which limits the overfitting. The Sharpe gain
   from the market cap (1.41 → 1.48) is small next to the uncertainty of a two-year Sharpe (about ±0.7). The drawdown
   reduction is the more solid part.
2. **Net bear sample** (BTC −38%, ETH −47%, SOL −73%, with a 2025 rally): real drawdowns are likely larger.
3. **No order-book depth**: every bet is assumed to fill at mid − 1c.
4. The live page and its rules are unchanged. Read-only research: no orders, no keys.

## Files and rerun

- `model/caps_bt.py`: the capped account simulation (matches `stakes_bt.simulate` exactly with no caps), the grid,
  the decision rule, the neighbours and where the cuts fell. Writes `reports/caps_*.csv` and
  `caps_equity_daily.csv.gz`.
- `model/report_caps.py`: `reports/fig_caps_*.png`, `reports/caps_tables.md`.
- `tests/test_caps.py`: the simulation with no caps matches the stakes simulation, and each cap and Kelly sizing
  behaves as specified.

```
python3 model/caps_bt.py          # about 30 seconds
python3 model/report_caps.py
```

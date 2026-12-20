# Risk caps on the live rules: test plan (fixed before running)

19 Dec 2026. Written and committed before any capped variant was run. Asked by Tim: test caps on the live book and
suggest the best, and report Sharpe for 3% per daily signal capped and uncapped. Results will go in
`reports/caps.md`.

## What stays fixed

Everything in `reports/stakes.md` / `model/stakes_bt.py` except the sizing and the caps below.
- Live rules: R3c in Stressed (bid − fee − smile fair ≥ 1c) + E14 in Trending up / down (same, ≤ 14 days to the
  window end). Monthly ladders, Nov 2024 – Nov 2026, bid = mid − 1c, fee 0.01·p·(1−p), marks at the 12:00 UTC mid,
  touched markets worth 0 from the day after their last untouched day (estimate). Each day: settle, mark, enter.
- **Accounts as before**: the all-coins account is three $3,333 sub-accounts, one per coin, not rebalanced; each
  single-coin account is $10,000. Every percentage below (stakes and caps) is a share of **that coin's account** on
  the day, marked. So in the all-coins account a 3% bet is $100 at the start (1% of the whole $10,000). This keeps
  "3% every day" the same bet as in the stakes report.
- No leverage: a day's bets are cut back pro rata to the cash on hand, after the caps.

## The grid (270 variants)

| setting | levels |
|---|---|
| bet size | flat 1%, 3%, 5%, 7% of the coin's account per entry; quarter Kelly |
| entry rule | every signal day (as now); add again only if the edge is ≥ 1c above the edge at the last entry ("edge step"); first signal day only |
| cap per market | none; 10% |
| cap per coin and direction (all reach levels, or all dip levels, of the coin) | none; 10%; 25% |
| cap on the coin's whole book | none; 30%; 50% |

- **Exposure** = the marked value of the open NO positions (what a touch would take from the account now) plus
  what is spent today. Caps only limit new bets; nothing is ever sold to get under a cap.
- **Order of cuts each day**: each bet is first cut to its market's room, then each coin-direction group pro rata to
  its room, then the whole day pro rata to the book room, then to the cash.
- **Quarter Kelly**: for buying NO at cost c with smile-fair touch probability q, the full Kelly stake is
  (1 − q − c)/(1 − c) = edge / (bid − fee) of the account. The target for a market is 0.25 × that × the account; on a
  day the entry rule allows, buy up to the target (never above it). The smile fair is treated as the true
  probability, which is the model's own assumption.
- **An entry counts only if something was bought**, so a signal fully blocked by a cap can enter later.

## Statistics (as in the stakes report)

Final value, annual return (compounded, 2.03 years), volatility, Sharpe (daily changes in the marked value,
calendar days, risk-free rate 0), max drawdown (marked, and at cost), worst month, average deployed, days the caps
or the cash cut a bet, worst loss cluster, largest single market, near ruin (below 50% of the start or more than
50% off the peak). Annual return in each half: Dec 2024 – Nov 2025 and Dec 2025 – Nov 2026 (split at 1 Dec 2025).

## Decision rule

Two drawdown budgets, because Tim has not set one: **L = 15% and L = 25%**.
1. Eligible: the all-coins account's max drawdown (marked) is no worse than −L; no account is near ruin, neither the
   all-coins account nor any of the three single-coin $10,000 accounts running the same variant; the all-coins
   annual return is positive in both halves.
2. Pick the eligible variant with the highest all-coins Sharpe. Variants within 0.05 of that Sharpe count as tied:
   among them take the one with the fewest active caps (market, coin-direction and book caps, plus an entry rule
   other than every day; Kelly counts as one), then the higher annual return.
3. **Recommendation: the L = 15% pick**, because the sample is a net bear market and in-sample drawdowns understate
   the risk. The L = 25% pick is reported as the more aggressive option.

Robustness, reported for each pick (not part of the rule): its one-step neighbours (each setting moved one level),
the three single-coin accounts, the two halves.

## Also reported (Tim's question)

3% per daily signal: uncapped, with each single cap on its own, edge step, first only, and the best capped 3%
variant, with Sharpe, annual return, max drawdown and worst month. Plus the same one-cap-at-a-time view at 5% and
7%, and a return-versus-drawdown chart of all 270 variants.

## Caveats known in advance

Choosing from 270 variants on one 2-year path overfits: the picked Sharpe is optimistic. Caps are risk controls,
not signals (they don't change any trade's edge), which limits the damage, but the neighbours and the halves are
the check. No order-book depth: larger bets are assumed to fill at mid − 1c. Read-only research; the live page is
not changed.

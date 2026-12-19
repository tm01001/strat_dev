# Paper trading book logs

Append-only CSVs written by `model/paper.py` on each monitor run and committed by `.github/workflows/monitor.yml`.
Hypothetical trades only. Never edit or reorder rows: equity and statistics are rebuilt from these files on every run.

| File | One row per | Key |
|---|---|---|
| `days.csv` | coin and UTC day on which the daily step ran (settle, mark, enter) | date, coin |
| `signals.csv` | best bet per day: rule, prices, smile fair, the rule's limit price, order-book depth at the limit | signal_id |
| `fills.csv` | signal per book: stake wanted, after caps, filled, NO shares, average YES price, what limited it | fill_id |
| `marks.csv` | held market per daily step: Polymarket bid, ask and mid | date, market_id |
| `settlements.csv` | resolved market: touched or not, NO payout, Polymarket's resolution time | market_id |

Prices are in cents of $1; money in US dollars. Settings: `config/paper.json`. Page: `site/paper/`.

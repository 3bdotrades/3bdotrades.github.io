# G1 and V2 replay

The replay used closed NQ bars and each fleet's recorded strategy books from July 13 through December 8, 2026. Training ended October 30. The holdout ran from November 2 through December 8, with contract-roll dates excluded. All 251 recorded V2 alerts after November 10 matched the V2 watcher using the bars available at the alert time. The replay uses the next minute's open, one tick against the entry and stop or time exit, and the stop on bars that touch both levels. Win rates exclude time exits unless a flip exit qualifies for the benchmark.

| Stage | Training | Holdout |
|---|---:|---:|
| V2 direct eval | 222/587 (37.8%) | 73/204 (35.8%) |
| V2 4:1 funded | 69/304 (22.7%) | 24/129 (18.6%) |
| V2 5:1 funded | 53/302 (17.5%) | 20/129 (15.5%) |
| V2 6:1 retry | 40/299 (13.4%) | 18/129 (14.0%) |
| V2 50K displacement benchmarks | 329/645 (51.0%) | 98/222 (44.1%) |
| V2 25K displacement benchmarks | 392/646 (60.7%) | 116/222 (52.3%) |
| G1 native eval | 263/692 (38.0%) | 127/325 (39.1%) |
| G1 4:1 funded | 67/372 (18.0%) | 74/357 (20.7%) |

V2 flip benchmarks replay the deployed-style reopen and afternoon displacement streams with a 30-minute gap. G1 uses its recorded WD entries as the flip proxy. Both are signal-level outcomes. Real account assignment, missed trades, fees, pass timing, withdrawal timing, and manual purchases also affect cash.

## Cash validation

Three weeks beginning November 16, 23, and 30 had pre-week archived holdings, settings, spend prices, and rate counts. The revised engine used October 30 replay estimates, the latest actual counts available at each cutoff, and payout delays observed by that cutoff. The previously available forecast code and the revised engine were evaluated retrospectively. Actual cash includes dated weekend transactions.

| Fleet | Replay receipts | Replay spend | Replay net | Actual receipts | Actual spend | Actual net |
|---|---:|---:|---:|---:|---:|---:|
| G1 | $17,861.80 | $10,142.46 | +$7,719.34 | $18,821.18 | $10,861.98 | +$7,959.20 |
| V2 | $16,015.79 | $5,809.83 | +$10,205.96 | $12,858.80 | $13,882.29 | −$1,023.49 |

V2's $11,229.45 net error included $8,072.46 in extra actual spending and $3,156.99 in excess modeled receipts. The tracker supplies fleet-wide funded conversion, so the forecast uses that observed conversion as a ceiling on each firm's replay estimate while keeping different first-attempt and retry rates. The roadmap shows an additional spending scenario using the prior four completed weeks' actual weekly spend and the same projected payouts. The error and the short validation window limit confidence in the 12-week forecast. [Frozen actual ledger](https://github.com/3bdotrades/3bdotrades.github.io/tree/837738b55ca3908459558d7931cbc414a4e4dafd)

## Programs

| 50K evaluation bracket | G1 holdout | V2 holdout |
|---|---:|---:|
| FTMO Pro | 110/322 (34.2%) | 73/203 (36.0%) |
| MFF Rapid EOD | 115/325 (35.4%) | 66/204 (32.4%) |
| FundedNext Futures Flex | 106/325 (32.6%) | 64/204 (31.4%) |

FTMO and MFF results are bracket outcomes. Their funded cash still uses estimated payout terms. FundedNext Flex models a $2,500 eval target, $1,500 trailing drawdown, 40% consistency, and $84.99 per new 50K eval at the published price from the third purchase onward. Its funded scenario uses a one-NQ trade with a 15-point stop and 10.5-point target to clear the $200 benchmark after fees. Payouts require five benchmark days and $500 of current-cycle profit, with a $250 minimum, a $1,500 cap at 50% of accumulated profit, and a 95% share. The model ends after five rewards. The funded benchmark strategy is a scenario. G1 has actual FundedNext evals, with no settled funded payout history available for validation. [FTMO Pro](https://ftmo.com/en/futures/comparison-table/) · [MFF Rapid EOD](https://help.myfundedfutures.com/en/articles/16158363-rapid-eod-50k-a-comprehensive-look) · [FundedNext Flex terms](https://helpfutures.fundednext.com/en/articles/18732222-fundednext-futures-flex) · [FundedNext allocation](https://helpfutures.fundednext.com/en/articles/17225812-how-many-accounts-can-i-hold-with-fundednext-futures-and-what-is-the-maximum-allocation-available)

The [replay script](tools/fleet_stage_replay.py) uses the local forward-study kit, Trade Alerts checkout, and trading-engine source. Pass the calendar boundaries with `--first 2026-07-13 --train-through 2026-10-30 --last 2026-12-08`. The output contains daily and aggregate counts and P&L by bracket.

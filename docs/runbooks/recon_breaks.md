# Runbook: End-of-day reconciliation breaks

**Input:** `recon_breaks` (one row per mismatch) · **When:** after the close, before sign-off

## Priority rule
1. **P1 - blocks tomorrow's pricing.** Fix tonight. Any BASKET break.
2. **P2 - money or positions at risk.** Resolve with the counterparty before next close. POSITION breaks.
3. **P3 - explain and monitor.** NAV differences inside a few bp with a known cause.

## Reason codes
| reason | likely cause | action | owner |
|---|---|---|---|
| `CORP_ACTION_SPLIT_<N>X` | the issuer's next-day PCF already reflects an N-for-1 split; our basket does not | update `data/basket.csv` shares x N to match the PCF, rerun `python -m monitoring.premarket_check`, confirm `official_pcf PASS` before the open | pricing engineer |
| `BASKET_DIFF` | issuer changed the basket (rebalance, add/drop), or our file is stale | get the issuer's notice, update the basket, rerun the pre-market check | pricing engineer |
| `QTY_DIFF` | usually a trade not yet settled (US equities settle T+1) or a booking error | find the trade(s) for that ticker today; if unsettled, expect it to clear tomorrow; if still open next day, escalate to operations | operations / custodian |
| `MISSING_AT_CUSTODIAN` / `MISSING_IN_OURS` | a position booked on one side only | check trade booking on both sides today; treat as P2 | operations |
| `NAV_DIFF_GT_1BP` | price-source difference (last trade vs closing auction), stale price, or a missed corporate action | compare closing prices per constituent with the administrator; if a corporate action is involved treat as P1 | fund accounting |

## Report must include
- One line summary: number of breaks by priority, and whether anything blocks tomorrow's open.
- Per break: what, likely cause, action, owner, deadline.
- Open questions the engineer must confirm (the agent cannot see trades or the administrator's prices).

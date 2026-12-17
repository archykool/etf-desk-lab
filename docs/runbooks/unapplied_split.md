# Runbook: Unapplied stock split

**Alert:** `PREMIUM_BREACH` (hundreds of bp, never clears) · **Layer:** output · **Severity:** critical

## Symptom
- `PREMIUM_BREACH` fires with a very large value (lab: 460 bp) and does **not** clear.
- **No** `STALE_PRICE` alert: prices keep updating.
- iNAV drops in one step (lab: about -4.5%, `inav_min` 40.55 -> 38.76) while LABX market price does not move.

## Impact
Quotes are built off iNAV, so the desk quotes LABX ~4.5% too cheap. Every fill at that price is a loss. Treat as critical.

## Check (in order)
1. **Which constituent jumped?** Find the stock whose price changed by roughly 1/N in one minute:
   `python scripts\q.py "select ticker, min(px) as lo, max(px) as hi, round(max(px)/min(px),1) as ratio from ticks where ticker <> 'LABX' group by ticker order by ratio desc limit 3"`
   A ratio near 2, 3, 4, 10 is a split signature.
2. **Is there a corporate action today?** `data\corp_actions.csv` for that ticker and date.
3. **Does our basket match the official PCF?** `python -m monitoring.premarket_check --day <day>` -> the `official_pcf` check shows `ours X vs official 10X`.

## Mitigate
**Pull LABX quotes first**, then tell the traders: "iNAV is wrong because the NVDA split was not applied to the basket; quotes are off."

## Fix
1. Update `data\basket.csv`: multiply the ticker's `shares_per_cu` by the split ratio (it must equal the official PCF).
2. Restart the pricing service.

## Verify
- `premarket_check` -> `official_pcf PASS`.
- Premium back within +/-25 bp for 10 consecutive LABX prints, `PREMIUM_BREACH ... CLEAR`.
- Only then resume quoting.

## Rollback
`git checkout -- data/basket.csv` restores the previous basket.

## Prevention
The pre-market check compares the basket to the official PCF and would have blocked the open. Find out why it was skipped or why the PCF was not updated.

## Lab reproduction
`python -m pricing.service --day 2026-12-15 --speed 600 --chaos split:NVDA:10:11:30`
Observed: NVDA 121.51 -> 12.15 at 11:30; FIRE 11:33 at 460.2 bp, max 504.6 bp, never cleared; 5,654 rows over 25 bp vs 418 normal.

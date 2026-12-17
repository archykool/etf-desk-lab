# Runbook: Feed stall (constituent price stops updating)

**Alert:** `STALE_PRICE` · **Layer:** input · **Severity:** high if the stock is moving

## Symptom
- `STALE_PRICE` fires for one or more tickers: "no update for 240s" (fires about 3 min after the last price).
- No `PREMIUM_BREACH` in most cases: pricing keeps using the last known price, so iNAV looks normal.
- `ticks` row count for the day is lower than expected (one missing row per ticker per stalled minute).

## Impact
iNAV silently uses an old price for the stalled stock. If that stock moves 6% while stalled at a ~5% weight, iNAV is off by ~30 bp and our quotes are wrong without any premium alert.

## Check (in order)
1. **Scope: one ticker or all?**
   `python scripts\q.py "select ticker, max(event_ts) as last_tick from ticks group by ticker order by last_tick limit 5"`
   - All tickers stale together -> our feed handler / connection is down (go to Mitigate, escalate to market-data support).
   - One ticker -> continue.
2. **Is the stock halted by the exchange?** Check the exchange halt list / vendor status. A halt is not our bug, but iNAV for that stock is still stale.
3. **Upstream health:** replayer / feed handler logs for errors or reconnects; queue size growing or not.

## Mitigate
- Tell the traders which ticker is stale, since when, and its weight in the basket.
- If the stale stock's weight x its likely move could exceed ~10 bp, widen or pull LABX quotes until prices resume.

## Fix
- Feed handler / connection: restart the feed component (in this lab: the replayer, via an approved `restart_replayer` request).
- Exchange halt: no fix; keep the trader informed and resume normal quoting when trading resumes.

## Verify
- `STALE_PRICE ... CLEAR` for the ticker.
- The ticker's last tick is within the last minute: rerun Check step 1.

## Rollback
Not applicable (no change was made to data or code).

## Lab reproduction
`python -m pricing.service --day 2026-12-15 --speed 600 --chaos stall:NVDA:11:00:15`
Observed: FIRE 11:03 (240 s), CLEAR 11:15; ticks 8,173 vs 8,188 normal (15 missing); no premium alert from the stall.

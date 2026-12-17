# Runbook: Pricing latency spike

**Alert:** `LATENCY_SPIKE` (p99 of last 200 ticks > 50 ms) · **Layer:** system · **Severity:** high

## Symptom
- `LATENCY_SPIKE` fires (lab: p99 1,202 ms vs ~12 ms normal).
- iNAV and premium values look **normal** - the numbers are right, they are just late.
- The alert stays on **after** the cause is gone, until the queue backlog drains.

## Impact
Quotes are based on stale iNAV. At real speed, a 12 s backlog means quoting off prices 12 s old; in a fast market that is adverse selection - people trade against us when our price is behind.

## Check (in order)
1. **Is the queue backing up?** Watch queue size (production: Kafka consumer lag). Growing = the consumer is slower than the feed.
2. **Is it still happening or just draining?** Compare latency of the most recent ticks:
   `python scripts\q.py "select strftime(time_bucket(interval '15 minutes', event_ts) at time zone 'America/New_York', '%H:%M') as et, round(avg(latency_ms)) as avg_ms, round(max(latency_ms)) as max_ms from ticks group by all order by et"`
   Falling steadily back toward ~1 ms = draining; still high in the latest buckets = ongoing.
3. **What changed?** Recent deploy, a new slow code path, the host CPU / memory, a DB write stall (batch flushes show up as spikes right after every 500th row - see notes/latency_investigation.md).

## Mitigate
- Widen or pull quotes while p99 is above threshold.
- If a recent deploy caused it: roll back first, investigate after.

## Fix
- Remove the slow path (profile with `py-spy` - Lab 3), or move I/O off the pricing hot path.
- If the backlog is huge and stale, consider restarting the consumer from the latest prices instead of replaying old ticks (in production: reset the Kafka consumer offset to latest, with trader sign-off).

## Verify
- `LATENCY_SPIKE ... CLEAR` and per-minute avg latency back to normal for 10 minutes.
- Queue size stable.

## Rollback
Revert the last deploy (`git revert <sha>`), redeploy.

## Lab reproduction
`python -m pricing.service --day 2026-12-15 --speed 600 --chaos latency:50:10:30:10`
Observed: injected 10:30-10:40; FIRE 10:31 at 1,202.7 ms; CLEAR 12:47 (backlog ~12.7 s wall x600 = ~127 market minutes); day avg 1,938 ms, p99 11,411 ms; iNAV and premium unchanged.

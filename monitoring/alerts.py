"""Lab 2 · Step 1.9  Four alert rules, plugged into the pricing service's on_tick hook.

Input-side:  STALE_PRICE          a constituent hasn't updated for > 3 market minutes
             MISSING_CONSTITUENT  a constituent has had no price at all 5 minutes after the open
Output-side: PREMIUM_BREACH       |premium| > 25 bp on 3 consecutive LABX prints
System-side: LATENCY_SPIKE        p99 of the last 200 tick latencies > 50 ms

Every alert has a FIRE event and a CLEAR event, and fires once per episode (no alert storms).
Times are market (event) time, so alerts line up with the data.
"""
from collections import deque

import numpy as np

STALE_SEC = 180
MISSING_GRACE_SEC = 300
PREMIUM_BPS = 25
PREMIUM_CONSECUTIVE = 3
LATENCY_WINDOW = 200
LATENCY_P99_MS = 50


class AlertEngine:
    def __init__(self, basket: dict[str, int], emit):
        self.tickers = set(basket)
        self.emit = emit                          # callable(row): print + store
        self.last_seen = {}                       # ticker -> event_ts of its last price, O(1) lookup
        self.first_ts = None
        self.lat = deque(maxlen=LATENCY_WINDOW)   # sliding window: append O(1), oldest drops out
        self.prem_run = 0                         # consecutive LABX prints over the threshold
        self.active = set()                       # (rule, subject) currently firing
        self.last_minute = None

    def _set(self, ts, rule, subject, on, value=0.0, detail=""):
        """Edge-triggered: emit only when an alert turns on or off, not on every tick."""
        key = (rule, subject)
        if on and key not in self.active:
            self.active.add(key)
            self.emit((ts, rule, subject, "FIRE", float(value), detail))
        elif not on and key in self.active:
            self.active.discard(key)
            self.emit((ts, rule, subject, "CLEAR", float(value), detail))

    def on_tick(self, m, last_px, fair, labx, row, latency_ms):
        ts, t = m["event_ts"], m["ticker"]
        if self.first_ts is None:
            self.first_ts = ts
        self.lat.append(latency_ms)

        if t != "LABX":                           # a fresh price clears stale / missing for that stock
            self.last_seen[t] = ts
            self._set(ts, "STALE_PRICE", t, False)
            self._set(ts, "MISSING_CONSTITUENT", t, False)
        elif row is not None:                     # LABX print: check the premium
            prem = row[3]
            self.prem_run = self.prem_run + 1 if abs(prem) > PREMIUM_BPS else 0
            if self.prem_run >= PREMIUM_CONSECUTIVE:
                self._set(ts, "PREMIUM_BREACH", "LABX", True, prem, f"{self.prem_run} prints over {PREMIUM_BPS} bp")
            elif self.prem_run == 0:
                self._set(ts, "PREMIUM_BREACH", "LABX", False, prem)

        if ts != self.last_minute:                # once per market minute: sweep the time-based rules
            self.last_minute = ts
            self._sweep(ts)

    def _sweep(self, ts):
        for t, seen in self.last_seen.items():
            age = (ts - seen).total_seconds()
            if age > STALE_SEC:
                self._set(ts, "STALE_PRICE", t, True, age, f"no update for {age:.0f}s")
        if (ts - self.first_ts).total_seconds() > MISSING_GRACE_SEC:
            for t in sorted(self.tickers - self.last_seen.keys()):
                self._set(ts, "MISSING_CONSTITUENT", t, True, detail="no price since the open")
        if len(self.lat) == self.lat.maxlen:
            p99 = float(np.percentile(self.lat, 99))
            self._set(ts, "LATENCY_SPIKE", "pricing", p99 > LATENCY_P99_MS, p99, f"p99 of last {LATENCY_WINDOW} ticks")

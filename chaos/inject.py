"""Lab 5 · Step 1.11  Fault injection. Three incident types, switched on from the command line.

  stall:TICKER:HH:MM:MINUTES     feed outage - drop every tick of TICKER for N market minutes
  split:TICKER:RATIO:HH:MM       unapplied stock split - TICKER's price / RATIO from HH:MM on,
                                 while basket.csv still has the pre-split share count
  latency:MS:HH:MM:MINUTES       slow pricing - every tick takes MS extra milliseconds for N minutes

Times are market time (ET) on the replayed day. What was injected, and when, is written to
runs/chaos_log.jsonl: that is the answer key for evaluating the triage agent in Lab 6,
so the agent must never be able to read it.
"""
import asyncio
import json
import time
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

ET = "America/New_York"
LOG = Path("runs/chaos_log.jsonl")


@dataclass
class Fault:
    kind: str
    subject: str
    start: pd.Timestamp
    end: pd.Timestamp | None          # None = until the end of the day (a split is permanent)
    amount: float                     # ratio for split, milliseconds for latency
    spec: str
    announced: bool = False

    def active(self, ts) -> bool:
        return ts >= self.start and (self.end is None or ts < self.end)


def parse(spec: str, day: str) -> Fault:
    p = spec.split(":")
    at = lambda hh, mm: pd.Timestamp(f"{day} {hh}:{mm}", tz=ET).tz_convert("UTC")
    if p[0] == "stall":                                   # stall:NVDA:11:00:15
        start = at(p[2], p[3])
        return Fault("stall", p[1], start, start + pd.Timedelta(minutes=int(p[4])), 0, spec)
    if p[0] == "split":                                   # split:NVDA:10:13:00
        return Fault("split", p[1], at(p[3], p[4]), None, float(p[2]), spec)
    if p[0] == "latency":                                 # latency:50:10:30:10
        start = at(p[2], p[3])
        return Fault("latency", "pricing", start, start + pd.Timedelta(minutes=int(p[4])), float(p[1]), spec)
    raise ValueError(f"unknown fault spec {spec!r}")


class Chaos:
    def __init__(self, specs: list[str], day: str):
        self.faults = [parse(s, day) for s in specs]
        if self.faults:
            LOG.parent.mkdir(exist_ok=True)

    async def apply(self, m: dict) -> dict | None:
        """Called by the pricing service on every tick. Returns the (maybe altered) tick, or None to drop it."""
        for f in self.faults:
            if not f.active(m["event_ts"]):
                continue
            self._announce(f, m["event_ts"])
            if f.kind == "stall" and m["ticker"] == f.subject:
                return None
            if f.kind == "split" and m["ticker"] == f.subject:
                m = {**m, "px": m["px"] / f.amount}
            if f.kind == "latency":
                await asyncio.sleep(f.amount / 1000)       # yields, so the replayer keeps filling the queue
        return m

    def _announce(self, f: Fault, ts) -> None:
        if f.announced:
            return
        f.announced = True
        et = ts.tz_convert(ET).strftime("%H:%M")
        print(f"[{et} ET] CHAOS {f.kind} on {f.subject} ({f.spec})")
        with LOG.open("a") as fh:
            fh.write(json.dumps({"wall": time.time(), "event_ts": str(ts), "kind": f.kind,
                                 "subject": f.subject, "spec": f.spec}) + "\n")

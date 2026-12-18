"""Lab 7 · Step 2.10  Performance gate for the pricing hot path. CI fails if p99 is above budget.

Runs the real price_stream + AlertEngine on a synthetic trading day (20 stocks x 390 minutes),
with no disk I/O, and measures the time from handing a tick to the consumer until it is priced.
No data files needed, so it runs on a clean CI machine.

Two kinds of gate:
  absolute  python tests/perf_gate.py --max-p99-us 300          catches disasters, any machine
  relative  python tests/perf_gate.py --code-dir base --out base.json     (time the main branch)
            python tests/perf_gate.py --baseline base.json --max-ratio 1.5   (this branch vs main)
The relative gate runs both on the same CI machine, so machine speed cancels out.
"""
import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

DEFAULT_P99_US = 300.0                                # generous: CI runners are slower and noisier


class NullStore:
    """Same interface as Store, but keeps only the latencies: we're timing compute, not disk."""
    def __init__(self):
        self.lat_ms = []

    def add(self, table, row):
        if table == "ticks":
            self.lat_ms.append(row[3])

    def flush(self, table=None):
        pass


def synthetic_day(seed: int = 7):
    rng = np.random.default_rng(seed)
    tickers = [f"S{i:02d}" for i in range(20)]
    basket = {t: int(rng.integers(300, 3000)) for t in tickers}
    px = {t: float(rng.uniform(50, 500)) for t in tickers}
    start = pd.Timestamp("2026-12-15 14:30", tz="UTC")
    ticks = []
    for minute in range(390):
        ts = start + pd.Timedelta(minutes=minute)
        for t in tickers:
            px[t] *= 1 + rng.normal(0, 0.0005)
            ticks.append((t, px[t], ts))
        ticks.append(("LABX", 40.0, ts))
    return basket, ticks


async def run_once() -> np.ndarray:
    from monitoring.alerts import AlertEngine        # imported late: --code-dir decides which code
    from pricing.service import price_stream

    basket, ticks = synthetic_day()
    store = NullStore()
    alerts = AlertEngine(basket, emit=lambda a: None)
    q: asyncio.Queue = asyncio.Queue(maxsize=1)

    async def producer():
        for t, px, ts in ticks:
            m = {"ticker": t, "px": px, "event_ts": ts, "sent": 0.0}
            await q.put(m)
            m["sent"] = time.perf_counter()   # stamp after the hand-off: we time processing, not queueing
        await q.put(None)

    await asyncio.gather(producer(), price_stream(q, basket, 25_000, store, on_tick=alerts.on_tick))
    return np.array(store.lat_ms) * 1000                      # microseconds


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-p99-us", type=float, default=float(os.environ.get("PERF_P99_US", DEFAULT_P99_US)))
    ap.add_argument("--code-dir", default=str(Path(__file__).resolve().parents[1]),
                    help="which checkout to time (default: this repo)")
    ap.add_argument("--out", help="write the result as JSON (used to record the main-branch baseline)")
    ap.add_argument("--baseline", help="JSON written by --out on the main branch")
    ap.add_argument("--max-ratio", type=float, default=1.5, help="fail if p99 > baseline p99 x this")
    a = ap.parse_args()
    sys.path.insert(0, str(Path(a.code_dir).resolve()))

    asyncio.run(run_once())                                   # warm-up run, not measured
    us = np.concatenate([asyncio.run(run_once()) for _ in range(3)])
    p50, p99 = float(np.percentile(us, 50)), float(np.percentile(us, 99))
    print(f"[{Path(a.code_dir).name}] hot path over {len(us):,} ticks: p50 {p50:.1f} us, p99 {p99:.1f} us")
    if a.out:
        Path(a.out).write_text(json.dumps({"p50_us": p50, "p99_us": p99}))

    ok = p99 <= a.max_p99_us
    print(f"  absolute: p99 {p99:.1f} <= {a.max_p99_us:.0f} us -> {'PASS' if ok else 'FAIL'}")
    if a.baseline:
        base = json.loads(Path(a.baseline).read_text())["p99_us"]
        ratio = p99 / base
        rel_ok = ratio <= a.max_ratio
        print(f"  relative: p99 {p99:.1f} vs main {base:.1f} us = {ratio:.2f}x (limit {a.max_ratio}x) "
              f"-> {'PASS' if rel_ok else 'FAIL'}")
        ok = ok and rel_ok
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

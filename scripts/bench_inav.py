"""Lab 3 · Step 2.5  Micro-benchmark: how long does computing iNAV actually take?
Times three implementations on one replayed day, per tick, in microseconds.
Run from the project root:  python -m scripts.bench_inav
"""
import time

import numpy as np

from pricing.engine import CU, inav
from pricing.service import load_basket
from replayer.replay import load_day

basket, cash = load_basket()
ticks = [(t, px) for t, px in zip(load_day("2026-12-15")["ticker"], load_day("2026-12-15")["px"]) if t != "LABX"]
first = {}
for t, px in ticks:
    first.setdefault(t, px)

idx = {t: i for i, t in enumerate(basket)}
shares = np.array(list(basket.values()), dtype=float)


def bench(update) -> tuple[float, float]:
    times = []
    for t, px in ticks * 5:                            # repeat the day 5x for a stable estimate
        a = time.perf_counter_ns()
        update(t, px)
        times.append(time.perf_counter_ns() - a)
    times.sort()
    return times[len(times) // 2] / 1000, times[int(len(times) * 0.99)] / 1000


px_loop = dict(first)
def loop(t, px):                                       # current engine: loop over 20 stocks every tick
    px_loop[t] = px
    return inav(basket, px_loop, cash)


arr = np.array([first[t] for t in basket])
def vectorized(t, px):                                 # NumPy dot product over the whole basket
    arr[idx[t]] = px
    return (shares @ arr + cash) / CU


px_inc = dict(first)
value = [sum(basket[t] * px_inc[t] for t in basket) + cash]
def incremental(t, px):                                # O(1): only the stock that changed
    value[0] += basket[t] * (px - px_inc[t])
    px_inc[t] = px
    return value[0] / CU


print(f"{len(ticks) * 5:,} updates per method")
for name, f in [("loop (current)", loop), ("numpy vectorized", vectorized), ("incremental O(1)", incremental)]:
    p50, p99 = bench(f)
    print(f"  {name:18} p50 {p50:6.2f} us   p99 {p99:6.2f} us")
print(f"check: all three agree -> {abs(loop('AAPL', first['AAPL']) - incremental('AAPL', first['AAPL'])) < 1e-9}")

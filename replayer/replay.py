"""Lab 0 · Step 1.3
Replay one trading day of minute bars into an asyncio queue, in time order,
sped up (default x60: one market minute per wall-clock second).

Run from the project root:  python replayer/replay.py --day 2026-12-15 --speed 600
"""
import argparse
import asyncio
import time

import pandas as pd

ET = "America/New_York"


def load_day(day: str) -> pd.DataFrame:
    """All ticks for one trading day (ET calendar date): 20 constituents + LABX."""
    bars = pd.read_parquet("data/bars.parquet")[["ts", "ticker", "px"]]
    labx = pd.read_parquet("data/labx_px.parquet")[["ts", "px"]].assign(ticker="LABX")
    ticks = pd.concat([bars, labx], ignore_index=True)
    ticks = ticks[ticks["ts"].dt.tz_convert(ET).dt.strftime("%Y-%m-%d") == day]
    if ticks.empty:
        raise SystemExit(f"no data for {day}; check data/bars.parquet")
    return ticks.sort_values(["ts", "ticker"]).reset_index(drop=True)


async def replay(q: asyncio.Queue, ticks: pd.DataFrame, speed: float = 60.0) -> None:
    """Producer: put one message per tick on the queue, paced by market time / speed."""
    t0_data = ticks["ts"].iloc[0]
    t0_wall = time.perf_counter()
    for ts, minute in ticks.groupby("ts", sort=True):
        due = (ts - t0_data).total_seconds() / speed        # when this minute should go out
        wait = due - (time.perf_counter() - t0_wall)
        if wait > 0:
            await asyncio.sleep(wait)
        for r in minute.itertuples(index=False):
            await q.put({"ticker": r.ticker, "px": float(r.px),
                         "event_ts": ts, "sent": time.perf_counter()})
    await q.put(None)                                       # end-of-day marker


async def demo_consumer(q: asyncio.Queue) -> None:
    """Stand-in for the pricing service: count ticks, print LABX once per market hour."""
    n, minutes, last_ts, start = 0, 0, None, time.perf_counter()
    while (m := await q.get()) is not None:
        n += 1
        if m["event_ts"] != last_ts:
            minutes, last_ts = minutes + 1, m["event_ts"]
        if m["ticker"] == "LABX" and minutes % 60 == 1:
            et = m["event_ts"].tz_convert(ET).strftime("%H:%M")
            print(f"{et} ET  LABX {m['px']:.2f}  queue size {q.qsize()}")
    print(f"done: {n:,} ticks over {minutes} market minutes in {time.perf_counter() - start:.1f}s")


async def main(day: str, speed: float) -> None:
    ticks = load_day(day)
    print(f"{day}: {len(ticks):,} ticks, {ticks.ticker.nunique()} tickers, speed x{speed:g}")
    q: asyncio.Queue = asyncio.Queue(maxsize=10_000)        # bounded: backpressure if consumer is slow
    await asyncio.gather(replay(q, ticks, speed), demo_consumer(q))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--day", default="2026-12-15", help="trading day in ET, YYYY-MM-DD")
    ap.add_argument("--speed", type=float, default=60.0, help="60 = one market minute per second")
    a = ap.parse_args()
    asyncio.run(main(a.day, a.speed))

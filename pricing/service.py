"""Lab 2 + 5 · Steps 1.8, 1.9, 1.11  Pricing service with alerts and fault injection.
Consume ticks from the replayer's queue, keep the last known price of every constituent,
recompute iNAV + quote on each tick, and write results to DuckDB in batches.

Run from the project root:  python -m pricing.service --day 2026-12-15 --speed 600
With a fault:               python -m pricing.service --day 2026-12-15 --speed 600 --chaos split:NVDA:10:13:00
"""
import argparse
import asyncio
import os
import time
from pathlib import Path

import duckdb
import pandas as pd

from chaos.inject import Chaos
from monitoring.alerts import AlertEngine
from pricing.engine import inav, premium_bps, quote
from replayer.replay import load_day, replay

DB = "data/live.duckdb"
SNAP_DIR = Path("data/snap")
SNAPSHOT_TABLES = ["ticks", "inav", "alerts"]   # allow-list for the agent; client_blocks is never here
SNAPSHOT_EVERY_SEC = 2.0                       # wall-clock seconds between snapshots
LOG = Path("runs/service.log")                 # operational log the agent can tail (never mentions chaos)


def log(line: str) -> None:
    LOG.parent.mkdir(exist_ok=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(line + "\n")
COLS = {
    "ticks": ["event_ts", "ticker", "px", "latency_ms"],
    "inav":  ["event_ts", "inav", "labx_px", "premium_bps", "bid", "ask", "n_priced"],
    "alerts": ["event_ts", "rule", "subject", "state", "value", "detail"],
}


def load_basket(path: str = "data/basket.csv") -> tuple[dict[str, int], float]:
    """basket.csv holds a CASH row; split it out so the engine only sees real stocks."""
    b = pd.read_csv(path)
    shares = dict(zip(b["ticker"], b["shares_per_cu"].astype(int)))
    cash = float(shares.pop("CASH", 0))
    return shares, cash


class Store:
    """Buffers rows in memory and writes them to DuckDB in batches (row-by-row inserts are slow)."""

    def __init__(self, path: str = DB, batch: int = 500):
        self.con = duckdb.connect(path)
        self.con.execute("create or replace table ticks(event_ts timestamptz, ticker varchar, "
                         "px double, latency_ms double)")
        self.con.execute("create or replace table inav(event_ts timestamptz, inav double, labx_px double, "
                         "premium_bps double, bid double, ask double, n_priced integer)")
        self.con.execute("create or replace table alerts(event_ts timestamptz, rule varchar, subject varchar, "
                         "state varchar, value double, detail varchar)")
        self.buf = {t: [] for t in COLS}
        self.batch = batch
        self.last_snap = 0.0
        SNAP_DIR.mkdir(parents=True, exist_ok=True)

    def add(self, table: str, row: tuple) -> None:
        self.buf[table].append(row)
        if len(self.buf[table]) >= self.batch:
            self.flush(table)

    def flush(self, table: str | None = None) -> None:
        for t in [table] if table else list(self.buf):
            if self.buf[t]:
                self.con.register("batch_df", pd.DataFrame(self.buf[t], columns=COLS[t]))
                self.con.execute(f"insert into {t} select * from batch_df")
                self.con.unregister("batch_df")
                self.buf[t].clear()
        if time.monotonic() - self.last_snap >= SNAPSHOT_EVERY_SEC:
            self.publish_snapshot()

    def publish_snapshot(self) -> None:
        """The writer publishes a read-only copy of allow-listed tables for the agent.
        Write to a temp file, then rename: a reader never sees a half-written file."""
        for t in SNAPSHOT_TABLES:
            tmp = SNAP_DIR / f"{t}.tmp.parquet"
            self.con.execute(f"copy {t} to '{tmp.as_posix()}' (format parquet)")
            os.replace(tmp, SNAP_DIR / f"{t}.parquet")
        self.last_snap = time.monotonic()


async def price_stream(q: asyncio.Queue, basket: dict[str, int], cash: float, store: Store,
                       inventory: int = 0, on_tick=None, chaos: Chaos | None = None) -> None:
    """Consumer: one tick in -> state update -> iNAV + quote -> rows out."""
    last_px: dict[str, float] = {}           # last known price per constituent (spec section 5)
    labx = None
    n, window, last_hb = 0, [], None
    while (m := await q.get()) is not None:
        if chaos and (m := await chaos.apply(m)) is None:        # Lab 5: a dropped tick never arrives
            continue
        t, px, ts = m["ticker"], m["px"], m["event_ts"]
        if t == "LABX":
            labx = px
        else:
            last_px[t] = px
        fair = inav(basket, last_px, cash) if len(last_px) == len(basket) else None
        row = None
        if fair is not None and labx is not None:
            bid, ask = quote(fair, inventory)
            row = (ts, fair, labx, premium_bps(labx, fair), bid, ask, len(last_px))
        latency_ms = (time.perf_counter() - m["sent"]) * 1000     # sent by replayer -> priced
        store.add("ticks", (ts, t, px, latency_ms))
        if row:
            store.add("inav", row)
        if on_tick:                                               # Lab 2 step 1.9 plugs alerts in here
            on_tick(m, last_px, fair, labx, row, latency_ms)
        n += 1
        window.append(latency_ms)
        et = ts.tz_convert("America/New_York")
        if et.minute % 15 == 0 and et.strftime("%H:%M") != last_hb:   # heartbeat every 15 market minutes
            last_hb = et.strftime("%H:%M")
            window.sort()
            log(f"{last_hb} ET INFO heartbeat ticks={n} queue={q.qsize()} "
                f"p99_ms_15m={window[int(len(window) * 0.99) - 1 if len(window) > 1 else 0]:.1f} "
                f"priced={len(last_px)}/{len(basket)}")
            window = []
    store.flush()


def summary(con) -> None:
    print(con.sql("""select count(*) as ticks,
                            round(avg(latency_ms), 3) as avg_ms,
                            round(quantile_cont(latency_ms, 0.99), 3) as p99_ms
                     from ticks"""))
    print(con.sql("""select count(*) as inav_rows,
                            round(min(inav), 2) as inav_min, round(max(inav), 2) as inav_max,
                            round(min(premium_bps), 1) as prem_min, round(max(premium_bps), 1) as prem_max,
                            count(*) filter (where abs(premium_bps) > 25) as rows_over_25bp
                     from inav"""))
    print(con.sql("""select strftime(event_ts at time zone 'America/New_York', '%H:%M') as et,
                            rule, subject, state, round(value, 1) as value, detail
                     from alerts order by event_ts, rule"""))


async def main(day: str, speed: float, faults: list[str]) -> None:
    basket, cash = load_basket()
    ticks = load_day(day)
    store = Store()

    def emit(a):                                   # alert sink: console + service log now, DuckDB at flush
        et = a[0].tz_convert("America/New_York").strftime("%H:%M")
        line = f"{a[3]:5} {a[1]:<20} {a[2]:<6} {a[4]:8.1f}  {a[5]}"
        print(f"[{et} ET] {line}")
        log(f"{et} ET ALERT {line}")
        store.add("alerts", a)

    alerts = AlertEngine(basket, emit)
    q: asyncio.Queue = asyncio.Queue(maxsize=10_000)
    print(f"{day}: {len(ticks):,} ticks, {len(basket)} constituents, cash {cash:,.0f}, speed x{speed:g}")
    LOG.unlink(missing_ok=True)                   # one log per replayed day
    log(f"09:30 ET INFO pricing service start day={day} constituents={len(basket)} cash={cash:,.0f}")
    await asyncio.gather(replay(q, ticks, speed), price_stream(q, basket, cash, store, on_tick=alerts.on_tick,
                                                         chaos=Chaos(faults, day)))
    store.flush()
    store.publish_snapshot()                       # final end-of-day snapshot
    summary(store.con)
    store.con.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--day", default="2026-12-15")
    ap.add_argument("--speed", type=float, default=60.0)
    ap.add_argument("--chaos", action="append", default=[],
                    help="stall:NVDA:11:00:15 | split:NVDA:10:13:00 | latency:50:10:30:10 (repeatable)")
    a = ap.parse_args()
    asyncio.run(main(a.day, a.speed, a.chaos))

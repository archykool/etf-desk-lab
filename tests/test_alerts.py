"""Alert rules on hand-built tick sequences: fire once, clear once, no storms."""
import pandas as pd

from monitoring.alerts import AlertEngine

T0 = pd.Timestamp("2026-12-15 14:30", tz="UTC")
BASKET = {"AAPL": 1, "MSFT": 1}


def run(events):
    out = []
    eng = AlertEngine(BASKET, out.append)
    for minute, ticker, prem, lat in events:
        row = (None, 0, 0, prem) if ticker == "LABX" else None
        eng.on_tick({"event_ts": T0 + pd.Timedelta(minutes=minute), "ticker": ticker}, {}, None, None, row, lat)
    return [(a[1], a[3]) for a in out]


def test_premium_needs_three_in_a_row_then_clears():
    ev = [(i, "AAPL", None, 1) for i in range(8)] + [(i, "MSFT", None, 1) for i in range(8)]
    ev += [(0, "LABX", 30, 1), (1, "LABX", 30, 1), (2, "LABX", 10, 1),       # 2 then reset: no fire
           (3, "LABX", 30, 1), (4, "LABX", 30, 1), (5, "LABX", 31, 1),       # 3rd in a row: fire
           (6, "LABX", 32, 1), (7, "LABX", 5, 1)]                            # still on, then clear
    ev.sort(key=lambda e: e[0])
    assert [a for a in run(ev) if a[0] == "PREMIUM_BREACH"] == [("PREMIUM_BREACH", "FIRE"), ("PREMIUM_BREACH", "CLEAR")]


def test_stale_fires_after_three_minutes_and_clears_on_update():
    ev = [(i, "AAPL", None, 1) for i in range(10)] + [(0, "MSFT", None, 1), (9, "MSFT", None, 1)]
    ev.sort(key=lambda e: e[0])
    assert [a for a in run(ev) if a[0] == "STALE_PRICE"] == [("STALE_PRICE", "FIRE"), ("STALE_PRICE", "CLEAR")]


def test_latency_spike_uses_rolling_p99():
    ev = [(i // 21, "AAPL", None, 1) for i in range(400)]
    ev += [(20 + i // 21, "AAPL", None, 200) for i in range(30)]             # 30 slow ticks > 1% of 200
    assert ("LATENCY_SPIKE", "FIRE") in run(ev)

"""Lab 2 · Step 1.10  Pre-market health check.
Runs before the open (in production: a scheduler at 06:30 ET). Exit code 0 = all clear to open,
1 = at least one FAIL, so a scheduler or on-call page can act on it without reading the output.

Run from the project root:  python -m monitoring.premarket_check --day 2026-12-15
"""
import argparse
import sys
from pathlib import Path

import duckdb
import pandas as pd

from pricing.engine import inav
from pricing.service import load_basket

ET = "America/New_York"
DATA = Path("data")


def check_basket_file():
    b = pd.read_csv(DATA / "basket.csv")
    stocks = b[b.ticker != "CASH"]
    problems = []
    if (b.ticker == "CASH").sum() != 1:
        problems.append("expected exactly one CASH row")
    if len(stocks) != 20:
        problems.append(f"expected 20 stocks, found {len(stocks)}")
    if (stocks.shares_per_cu <= 0).any():
        problems.append("non-positive share counts")
    return ("FAIL", "; ".join(problems)) if problems else ("PASS", f"{len(stocks)} stocks + CASH")


def check_official_pcf():
    """Our basket must match the issuer's published PCF for today (catches unapplied splits)."""
    path = DATA / "official_pcf.csv"
    if not path.exists():
        return "FAIL", "official PCF not received (data/official_pcf.csv missing)"
    ours = pd.read_csv(DATA / "basket.csv").set_index("ticker")["shares_per_cu"]
    theirs = pd.read_csv(path).set_index("ticker")["shares_per_cu"]
    diff = ours.to_frame("ours").join(theirs.to_frame("official"), how="outer")
    diff = diff[diff.ours != diff.official]
    if diff.empty:
        return "PASS", "basket matches official PCF"
    rows = ", ".join(f"{t}: ours {r.ours} vs official {r.official}" for t, r in diff.iterrows())
    return "FAIL", f"basket differs from PCF -> {rows}"


def prior_closes(day: str) -> tuple[str | None, dict[str, float]]:
    bars = pd.read_parquet(DATA / "bars.parquet")
    d = bars["ts"].dt.tz_convert(ET).dt.strftime("%Y-%m-%d")
    prev_days = sorted(x for x in d.unique() if x < day)
    if not prev_days:
        return None, {}
    prev = bars[d == prev_days[-1]].sort_values("ts")
    return prev_days[-1], prev.groupby("ticker")["px"].last().to_dict()


def check_prior_closes(day):
    prev, closes = prior_closes(day)
    if prev is None:
        return "FAIL", "no previous trading day in data"
    basket, _ = load_basket()
    missing = sorted(set(basket) - set(closes))
    return ("FAIL", f"no {prev} close for {missing}") if missing else ("PASS", f"all 20 closes from {prev}")


def check_corp_actions(day):
    path = DATA / "corp_actions.csv"
    if not path.exists():
        return "WARN", "corp_actions.csv missing; cannot confirm no splits/dividends today"
    ca = pd.read_csv(path, dtype=str)
    basket, _ = load_basket()
    today = ca[(ca.effective_date == day) & ca.ticker.isin(basket)]
    if today.empty:
        return "PASS", "no corporate actions effective today"
    items = ", ".join(f"{r.ticker} {r.action} {r.ratio}" for r in today.itertuples())
    return "WARN", f"effective today: {items} (confirm the PCF check above passed)"


def check_pricing_smoke(day):
    """Price yesterday's closes through the engine; result must be sane and near yesterday's LABX."""
    prev, closes = prior_closes(day)
    basket, cash = load_basket()
    fair = inav(basket, closes, cash)
    if fair is None:
        return "FAIL", "engine returned None on prior closes"
    labx = pd.read_parquet(DATA / "labx_px.parquet")
    labx = labx[labx.ts.dt.tz_convert(ET).dt.strftime("%Y-%m-%d") == prev]
    last = float(labx.sort_values("ts").px.iloc[-1])
    gap_bps = (last - fair) / fair * 1e4
    status = "PASS" if abs(gap_bps) < 50 else "FAIL"
    return status, f"iNAV on {prev} closes = {fair:.4f}, LABX close {last:.2f} ({gap_bps:+.1f} bp)"


def check_storage():
    """Can we open the live DB for writing? Fails if a leftover process still holds the lock."""
    try:
        duckdb.connect(str(DATA / "live.duckdb")).close()
        return "PASS", "data/live.duckdb writable"
    except Exception as e:                                   # noqa: BLE001 - report any lock / IO error
        return "FAIL", f"cannot open data/live.duckdb: {e.__class__.__name__}"


def main(day: str) -> int:
    checks = [
        ("basket_file", check_basket_file),
        ("official_pcf", check_official_pcf),
        ("prior_closes", lambda: check_prior_closes(day)),
        ("corp_actions", lambda: check_corp_actions(day)),
        ("pricing_smoke", lambda: check_pricing_smoke(day)),
        ("storage", check_storage),
    ]
    print(f"Pre-market check for {day}")
    worst = "PASS"
    for name, fn in checks:
        try:
            status, detail = fn()
        except Exception as e:                               # noqa: BLE001 - a crashing check is a FAIL
            status, detail = "FAIL", f"check crashed: {e!r}"
        print(f"  {status:<4}  {name:<14} {detail}")
        if status == "FAIL" or (status == "WARN" and worst == "PASS"):
            worst = status
    print(f"RESULT: {worst}  ->  {'do NOT open' if worst == 'FAIL' else 'clear to open'}")
    return 1 if worst == "FAIL" else 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--day", default="2026-12-15")
    sys.exit(main(ap.parse_args().day))

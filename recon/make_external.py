"""Lab 4 · Step 2.8  Make the end-of-day files that, on a real desk, come from outside.

Writes to data/recon/ for one trading day:
  our_pos.csv        our books: LABX inventory plus the stock hedge we put on (from the engine)
  custodian_pos.csv  the custodian's statement: same, except MSFT is 100 shares short (unsettled trade)
  official_pcf.csv   the issuer's PCF for the next day (with --split NVDA:10, NVDA shares x10)
  admin_nav.csv      the fund administrator's NAV: priced AAPL at the closing-auction price (+0.3%)

Each difference is planted on purpose; recon.sql must find all of them.
Run from the project root:  python -m recon.make_external --day 2026-12-15 [--split NVDA:10]
"""
import argparse
from pathlib import Path

import pandas as pd

from pricing.engine import CU, hedge_orders
from pricing.service import load_basket

ET = "America/New_York"
OUT = Path("data/recon")
INVENTORY = 20_000                 # desk ended the day long 20,000 LABX


def closes(day: str) -> dict[str, float]:
    bars = pd.read_parquet("data/bars.parquet")
    d = bars[bars["ts"].dt.tz_convert(ET).dt.strftime("%Y-%m-%d") == day].sort_values("ts")
    return d.groupby("ticker")["px"].last().to_dict()


def main(day: str, split: str | None) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    basket, cash = load_basket()
    px = closes(day)

    # 1) positions: our books vs the custodian
    hedge = hedge_orders(basket, INVENTORY)
    ours = pd.DataFrame([("LABX", INVENTORY)] + list(hedge.items()), columns=["ticker", "qty"])
    ours.to_csv(OUT / "our_pos.csv", index=False)
    custodian = ours.copy()
    custodian.loc[custodian.ticker == "MSFT", "qty"] -= 100          # one trade not yet settled
    custodian.to_csv(OUT / "custodian_pos.csv", index=False)

    # 2) next day's PCF from the issuer
    pcf = pd.read_csv("data/basket.csv")
    if split:
        tkr, ratio = split.split(":")
        pcf.loc[pcf.ticker == tkr, "shares_per_cu"] *= int(ratio)
    pcf.to_csv(OUT / "official_pcf.csv", index=False)

    # 3) the administrator's official NAV: same basket, but AAPL at the closing-auction price
    admin_px = dict(px, AAPL=px["AAPL"] * 1.003)
    admin_nav = (sum(sh * admin_px[t] for t, sh in basket.items()) + cash) / CU
    pd.DataFrame([{"date": day, "nav": round(admin_nav, 6)}]).to_csv(OUT / "admin_nav.csv", index=False)

    print(f"wrote {OUT}/ for {day}: our_pos, custodian_pos (MSFT -100), official_pcf"
          f"{' (' + split + ')' if split else ''}, admin_nav (AAPL +0.3%)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--day", default="2026-12-15")
    ap.add_argument("--split", help="e.g. NVDA:10 - the issuer's next-day PCF reflects a split")
    a = ap.parse_args()
    main(a.day, a.split)

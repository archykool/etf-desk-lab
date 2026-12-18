"""Lab 4 · Step 2.8  Run the reconciliation and publish the breaks.

Computes our own end-of-day NAV, loads the external files, runs recon/recon.sql, prints the breaks,
and writes data/snap/recon_breaks.parquet (aggregated breaks only, no client data) for the agent.
Run from the project root:  python -m recon.run_recon --day 2026-12-15
"""
import argparse
import os
from pathlib import Path

import duckdb
import pandas as pd

from pricing.engine import CU
from pricing.service import load_basket
from recon.make_external import closes

IN = Path("data/recon")
SNAP = Path("data/snap")


def main(day: str) -> None:
    basket, cash = load_basket()
    px = closes(day)
    our_nav = (sum(sh * px[t] for t, sh in basket.items()) + cash) / CU

    con = duckdb.connect("data/recon.duckdb")
    con.register("our_pos_df", pd.read_csv(IN / "our_pos.csv"))
    con.register("custodian_pos_df", pd.read_csv(IN / "custodian_pos.csv"))
    con.register("our_basket_df", pd.read_csv("data/basket.csv"))
    con.register("official_pcf_df", pd.read_csv(IN / "official_pcf.csv"))
    con.register("admin_nav_df", pd.read_csv(IN / "admin_nav.csv", dtype={"date": str}))
    con.register("our_nav_df", pd.DataFrame([{"date": day, "nav": our_nav}]))
    for v in ["our_pos", "custodian_pos", "our_basket", "official_pcf", "admin_nav", "our_nav"]:
        con.execute(f"create or replace view {v} as select * from {v}_df")

    con.execute(Path("recon/recon.sql").read_text())
    con.execute(f"alter table recon_breaks add column if not exists day varchar default '{day}'")
    admin = float(pd.read_csv(IN / "admin_nav.csv")["nav"].iloc[0])
    print(f"our NAV {our_nav:.6f}  vs  admin NAV {admin:.6f}  ({(our_nav - admin) / admin * 1e4:+.2f} bp)")
    print(con.sql("select kind, item, ours, theirs, diff, reason, counterparty from recon_breaks order by kind, item"))

    SNAP.mkdir(parents=True, exist_ok=True)
    tmp = SNAP / "recon_breaks.tmp.parquet"
    con.execute(f"copy recon_breaks to '{tmp.as_posix()}' (format parquet)")
    os.replace(tmp, SNAP / "recon_breaks.parquet")
    n = con.execute("select count(*) from recon_breaks").fetchall()[0][0]
    print(f"{n} breaks -> {SNAP / 'recon_breaks.parquet'}")
    con.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--day", default="2026-12-15")
    main(ap.parse_args().day)

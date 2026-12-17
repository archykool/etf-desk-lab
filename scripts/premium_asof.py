"""Lab 3 · Step 2.6  Run sql/premium_asof.sql and compare it with what the alert rule saw.
Run from the project root after a pricing.service run:  python -m scripts.premium_asof --day 2026-12-15
"""
import argparse
from pathlib import Path

import duckdb

ap = argparse.ArgumentParser()
ap.add_argument("--day", default="2026-12-15")
day = ap.parse_args().day

con = duckdb.connect()
con.execute("create temp table aligned as " + Path("sql/premium_asof.sql").read_text(), {"day": day})

print("1) Does the aligned premium match the answer key? (should be within ~1 bp all day)")
print(con.sql("""select count(*) as minutes,
                        round(max(abs(premium_bps - injected_bps)), 2) as max_err_bp,
                        round(avg(abs(premium_bps - injected_bps)), 2) as avg_err_bp,
                        max(stalest_min) as stalest_price_min
                 from aligned"""))

con.execute("attach 'data/live.duckdb' as live (read_only)")
print("2) Around the 14:00 episode: what the alert rule saw vs the aligned premium")
print(con.sql("""
    with seen as (                                  -- premium at the moment each LABX print arrived
        select event_ts, premium_bps,
               lag(labx_px) over (order by rowid) as prev_px, labx_px
        from live.inav
    )
    select a.et, a.injected_bps, a.premium_bps as aligned_bps, round(s.premium_bps, 1) as rule_saw_bps,
           case when abs(s.premium_bps) > 25 then 'over' else 'UNDER' end as rule,
           case when abs(a.premium_bps) > 25 then 'over' else 'UNDER' end as aligned
    from aligned a
    left join seen s on s.event_ts = a.ts and s.labx_px is distinct from s.prev_px
    where a.et between '13:58' and '14:08'
    order by a.ts"""))

print("3) Rolling 30-minute average premium (window function), sampled every 30 minutes")
print(con.sql("select et, premium_bps, premium_30m_avg from aligned where minute(ts) % 30 = 0 order by ts"))

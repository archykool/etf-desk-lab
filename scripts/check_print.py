"""Premium measured at the exact moment each LABX print arrives (what the alert rule sees)."""
import duckdb

con = duckdb.connect("data/live.duckdb", read_only=True)
print(con.sql("""
    with x as (
        select rowid as r, event_ts, labx_px, premium_bps,
               lag(labx_px) over (order by rowid) as prev_px
        from inav
    )
    select strftime(x.event_ts at time zone 'America/New_York', '%H:%M') as et,
           round(x.premium_bps, 1) as at_labx_print,
           round(p.sim_premium_bps, 1) as injected,
           case when abs(x.premium_bps) > 25 then 'over' else 'UNDER' end as rule_sees
    from x
    join read_parquet('data/labx_px.parquet') p on date_trunc('minute', x.event_ts) = p.ts
    where x.labx_px is distinct from x.prev_px
      and et between '13:58' and '14:08'
    order by x.r
"""))

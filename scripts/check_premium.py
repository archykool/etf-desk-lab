"""Compare measured premium vs the injected answer key, minute by minute, around the episode."""
import duckdb

con = duckdb.connect("data/live.duckdb", read_only=True)
print(con.sql("""
    select strftime(i.event_ts at time zone 'America/New_York', '%H:%M') as et,
           round(min(i.premium_bps), 1) as lo,
           round(max(i.premium_bps), 1) as hi,
           round(any_value(p.sim_premium_bps), 1) as injected
    from inav i
    join read_parquet('data/labx_px.parquet') p
      on date_trunc('minute', i.event_ts) = p.ts
    where et between '13:58' and '14:08'
    group by et order by et
"""))

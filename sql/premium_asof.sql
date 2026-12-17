-- Lab 3 · Step 2.6  Time-aligned iNAV and premium, one row per LABX print.
-- For every LABX price at minute T, take each constituent's last price AS OF T (never a later one),
-- rebuild iNAV from those prices, then compare. Parameter $day = trading day 'YYYY-MM-DD' (ET).
with labx as (
    select ts, px as labx_px, sim_premium_bps
    from read_parquet('data/labx_px.parquet')
    where strftime(ts at time zone 'America/New_York', '%Y-%m-%d') = $day
),
basket as (
    select ticker, shares_per_cu from read_csv_auto('data/basket.csv') where ticker <> 'CASH'
),
cash as (
    select shares_per_cu as cash from read_csv_auto('data/basket.csv') where ticker = 'CASH'
),
grid as (                                   -- one row per (LABX print, constituent)
    select l.ts, b.ticker, b.shares_per_cu from labx l cross join basket b
),
priced as (                                 -- ASOF: latest constituent price at or before each LABX print
    select g.ts, g.ticker, g.shares_per_cu, p.px, p.ts as px_ts
    from grid g
    asof join read_parquet('data/bars.parquet') p
      on g.ticker = p.ticker and g.ts >= p.ts
),
nav as (
    select ts, (sum(shares_per_cu * px) + any_value(c.cash)) / 50000 as inav,
           count(*) as n_priced,
           max(date_diff('minute', px_ts, ts)) as stalest_min        -- how old the oldest price was
    from priced, cash c
    group by ts
)
select strftime(l.ts at time zone 'America/New_York', '%H:%M') as et,
       l.labx_px, round(n.inav, 4) as inav,
       round((l.labx_px - n.inav) / n.inav * 1e4, 1) as premium_bps,
       round(l.sim_premium_bps, 1) as injected_bps,
       round(avg((l.labx_px - n.inav) / n.inav * 1e4)
             over (order by l.ts rows between 29 preceding and current row), 1) as premium_30m_avg,
       n.n_priced, n.stalest_min, l.ts
from labx l join nav n using (ts)
order by l.ts

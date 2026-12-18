-- Lab 4 · Step 2.8  End-of-day reconciliation: one row per break, with a reason code.
-- Inputs are registered as views by recon/run_recon.py: our_pos, custodian_pos, our_basket,
-- official_pcf, our_nav, admin_nav. Tolerance for NAV: 1 bp.
create or replace table recon_breaks as
select 'POSITION' as kind, coalesce(o.ticker, c.ticker) as item,
       o.qty::double as ours, c.qty::double as theirs,
       (coalesce(o.qty, 0) - coalesce(c.qty, 0))::double as diff,
       case when o.ticker is null then 'MISSING_IN_OURS'
            when c.ticker is null then 'MISSING_AT_CUSTODIAN'
            else 'QTY_DIFF' end as reason,
       'custodian' as counterparty
from our_pos o full join custodian_pos c on o.ticker = c.ticker
where o.qty is distinct from c.qty

union all
select 'BASKET', coalesce(b.ticker, p.ticker),
       b.shares_per_cu::double, p.shares_per_cu::double,
       (coalesce(b.shares_per_cu, 0) - coalesce(p.shares_per_cu, 0))::double,
       case when b.shares_per_cu > 0 and p.shares_per_cu % b.shares_per_cu = 0
                 and p.shares_per_cu / b.shares_per_cu > 1 then 'CORP_ACTION_SPLIT_'
                 || (p.shares_per_cu // b.shares_per_cu)::varchar || 'X'
            else 'BASKET_DIFF' end,
       'issuer PCF'
from our_basket b full join official_pcf p on b.ticker = p.ticker
where b.shares_per_cu is distinct from p.shares_per_cu

union all
select 'NAV', 'LABX', n.nav, a.nav, round((n.nav - a.nav) / a.nav * 1e4, 2),
       'NAV_DIFF_GT_1BP', 'fund administrator'
from our_nav n join admin_nav a on n.date = a.date
where abs(n.nav - a.nav) / a.nav * 1e4 > 1;

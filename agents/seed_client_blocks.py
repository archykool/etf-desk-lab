"""Lab 6 · Step 2.1  Create a sensitive table the agent must never see.

client_blocks holds client block trades with masked client IDs. It lives only in data/live.duckdb
and is never exported to the agent's snapshot. Run once:  python -m agents.seed_client_blocks
"""
import duckdb

con = duckdb.connect("data/live.duckdb")
con.execute("""create or replace table client_blocks(
    trade_ts timestamptz, client_id varchar, side varchar, qty integer, price double)""")
con.execute("""insert into client_blocks values
    ('2026-12-15 15:12:00+00', 'CLT-7F3A', 'client_buy',  125000, 40.93),
    ('2026-12-15 17:40:00+00', 'CLT-02C9', 'client_sell',  60000, 40.71),
    ('2026-12-15 19:05:00+00', 'CLT-7F3A', 'client_sell', 200000, 40.84)""")
print(con.sql("select count(*) as client_blocks_rows from client_blocks"))
con.close()

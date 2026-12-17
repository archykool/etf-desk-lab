"""Try the agent's connection: what it can see, and what it can't."""
from agents.agent_db import connect_readonly

con = connect_readonly()
print(con.sql("show tables"))
print(con.sql("select rule, state, count(*) as n from alerts group by all"))
for q in ["select * from client_blocks",
          "select * from read_csv('runs/chaos_log.jsonl')",
          "attach 'data/live.duckdb' as live"]:
    try:
        con.execute(q)
        print("ALLOWED?!", q)
    except Exception as e:
        print("blocked:", q[:45], "->", type(e).__name__)

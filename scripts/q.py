"""Run one read-only SQL query against data/live.duckdb (stop the pricing service first).
Usage:  python scripts/q.py "select rule, state, count(*) from alerts group by all"
"""
import sys

import duckdb

con = duckdb.connect("data/live.duckdb", read_only=True)
print(con.sql(" ".join(sys.argv[1:])))

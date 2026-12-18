"""Lab 6 · Step 2.1  The only database connection the agent ever gets.

Permission boundary, three layers:
1. Allow-list: only tables in AGENT_TABLES are copied into the snapshot (written by the pricing
   service). client_blocks is not on the list, so it never leaves data/live.duckdb.
2. Fresh in-memory copy: each call loads the snapshot into a new in-memory DuckDB, so the agent
   never touches the live file and can't block the pricing service's writes.
3. File access off: after loading, external access is disabled and the setting is locked, so SQL
   like read_csv('runs/chaos_log.jsonl') or ATTACH 'data/live.duckdb' fails.
"""
from pathlib import Path

import duckdb

AGENT_TABLES = ["ticks", "inav", "alerts", "recon_breaks"]   # allow-list; anything else is invisible
SNAP_DIR = Path("data/snap")


def connect_readonly(snap_dir: Path = SNAP_DIR) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()                          # in-memory database, gone when closed
    for t in AGENT_TABLES:
        f = snap_dir / f"{t}.parquet"
        if f.exists():
            con.execute(f"create table {t} as select * from read_parquet('{f.as_posix()}')")
    con.execute("set enable_external_access = false")   # no more file reads, no ATTACH
    con.execute("set lock_configuration = true")         # and the agent can't turn it back on
    return con

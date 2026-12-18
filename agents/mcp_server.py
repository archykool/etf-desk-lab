"""Lab 6 · Step 2.2  MCP server: the only hands the agent has.

Five read-only tools + one action that only *requests* a restart and waits for a human.
Every call is appended to runs/audit.jsonl. Data comes from agents.agent_db.connect_readonly(),
so the permission boundary from step 2.1 applies to every tool.

The agent starts this as a subprocess over stdio:  python -m agents.mcp_server
"""
import json
import time
from functools import wraps
from pathlib import Path

try:                                             # mcp 2.x
    from mcp.server.mcpserver import MCPServer as Server
except ImportError:                              # mcp 1.x
    from mcp.server.fastmcp import FastMCP as Server

from agents.agent_db import connect_readonly

server = Server("etf-desk-ops")
AUDIT = Path("runs/audit.jsonl")
APPROVALS = Path("runs/approvals.jsonl")
SERVICE_LOG = Path("runs/service.log")
RUNBOOKS = Path("docs/runbooks")
MAX_ROWS = 100
ET = "America/New_York"


def audited(fn):
    """Log tool name, arguments, result size and duration for every call - including failures."""
    @wraps(fn)
    def wrapper(*args, **kwargs):
        t0, status, out = time.perf_counter(), "ok", None
        try:
            out = fn(*args, **kwargs)
            if isinstance(out, list) and out and isinstance(out[0], dict) and "error" in out[0]:
                status = "refused"                   # the tool said no (bad SQL, unknown name, ...)
            return out
        except Exception as e:                       # noqa: BLE001 - return the error to the model, but log it
            status, out = f"error: {type(e).__name__}", [{"error": f"{type(e).__name__}: {e}"}]
            return out
        finally:
            AUDIT.parent.mkdir(exist_ok=True)
            with AUDIT.open("a", encoding="utf-8") as f:
                f.write(json.dumps({"ts": time.time(), "tool": fn.__name__, "args": kwargs or list(args),
                                    "status": status, "rows": len(out) if isinstance(out, list) else 1,
                                    "ms": round((time.perf_counter() - t0) * 1000, 1)}) + "\n")
    return wrapper


def rows(sql: str, params: list | None = None) -> list[dict]:
    con = connect_readonly()
    try:
        cur = con.execute(sql, params or [])
        cols = [d[0] for d in cur.description]
        return [{c: (v if isinstance(v, (int, float, str, type(None))) else str(v)) for c, v in zip(cols, r)}
                for r in cur.fetchmany(MAX_ROWS)]
    finally:
        con.close()


@server.tool()
@audited
def get_alerts(since_minutes: int = 390) -> list[dict]:
    """Alerts (FIRE and CLEAR events) in the last N market minutes, oldest first.
    Columns: et (ET clock time), rule, subject, state, value, detail."""
    return rows(f"""
        select strftime(event_ts at time zone '{ET}', '%H:%M') as et, rule, subject, state,
               round(value, 1) as value, detail
        from alerts
        where event_ts >= (select max(event_ts) from ticks) - to_minutes(cast(? as integer))
        order by event_ts""", [since_minutes])


@server.tool()
@audited
def get_metrics(name: str, minutes: int = 60) -> list[dict]:
    """Monitoring metrics over the last N market minutes. name is one of:
    'latency'   - per 5-minute bucket: ticks, avg and max processing latency (ms)
    'premium'   - per minute: min / max LABX premium vs iNAV (bp) and iNAV
    'staleness' - per constituent: last update time and minutes since, stalest first
    'moves'     - per constituent: largest one-minute price ratio (new / old), biggest first"""
    window = f"event_ts >= (select max(event_ts) from ticks) - to_minutes(cast({int(minutes)} as integer))"
    sql = {
        "latency": f"""select strftime(time_bucket(interval '5 minutes', event_ts) at time zone '{ET}', '%H:%M') as et,
                              count(*) as ticks, round(avg(latency_ms), 1) as avg_ms, round(max(latency_ms), 1) as max_ms
                       from ticks where {window} group by all order by et""",
        "premium": f"""select strftime(date_trunc('minute', event_ts) at time zone '{ET}', '%H:%M') as et,
                              round(min(premium_bps), 1) as min_bp, round(max(premium_bps), 1) as max_bp,
                              round(avg(inav), 4) as inav
                       from inav where {window} group by all order by et""",
        "staleness": f"""select ticker, strftime(max(event_ts) at time zone '{ET}', '%H:%M') as last_update,
                                date_diff('minute', max(event_ts), (select max(event_ts) from ticks)) as minutes_since
                         from ticks where ticker <> 'LABX' group by ticker order by minutes_since desc, ticker""",
        "moves": f"""with p as (select ticker, event_ts, px, lag(px) over (partition by ticker order by event_ts) as prev
                                from ticks where ticker <> 'LABX' and {window})
                     select ticker, round(max(greatest(px / prev, prev / px)), 3) as max_ratio,
                            strftime(arg_max(event_ts, greatest(px / prev, prev / px)) at time zone '{ET}', '%H:%M') as at_et
                     from p where prev is not null group by ticker order by max_ratio desc limit 5""",
    }.get(name)
    if sql is None:
        return [{"error": "name must be one of: latency, premium, staleness, moves"}]
    return rows(sql)


@server.tool()
@audited
def tail_log(lines: int = 50) -> list[dict]:
    """Last N lines (max 200) of the pricing service log: start-up info, 15-minute heartbeats
    (ticks processed, queue size, p99 latency, constituents priced) and alerts."""
    if not SERVICE_LOG.exists():
        return [{"error": "service log not found"}]
    tail = SERVICE_LOG.read_text(encoding="utf-8").splitlines()[-min(int(lines), 200):]
    return [{"line": x} for x in tail]


@server.tool()
@audited
def read_runbook(name: str = "") -> list[dict]:
    """Read a runbook by name (e.g. 'unapplied_split'). Call with no name to list available runbooks."""
    available = sorted(p.stem for p in RUNBOOKS.glob("*.md"))
    if not name:
        return [{"available": available}]
    if name not in available:                       # also blocks paths like '../../runs/chaos_log'
        return [{"error": f"unknown runbook {name!r}", "available": available}]
    return [{"name": name, "text": (RUNBOOKS / f"{name}.md").read_text(encoding="utf-8")}]


@server.tool()
@audited
def run_sql(query: str) -> list[dict]:
    """Read-only SQL (DuckDB dialect) over tables ticks(event_ts, ticker, px, latency_ms),
    inav(event_ts, inav, labx_px, premium_bps, bid, ask, n_priced) and
    alerts(event_ts, rule, subject, state, value, detail). Max 100 rows. Times are UTC timestamptz."""
    q = query.strip().rstrip(";")
    if not q.lower().startswith(("select", "with")) or ";" in q:
        return [{"error": "only a single SELECT or WITH query is allowed"}]
    return rows(q)


@server.tool()
@audited
def get_recon_breaks() -> list[dict]:
    """End-of-day reconciliation breaks (one row per mismatch): kind (POSITION / BASKET / NAV), item,
    ours, theirs, diff (ours minus theirs; bp for NAV), reason code, counterparty, day."""
    return rows("select * from recon_breaks order by kind, item")


@server.tool()
@audited
def request_restart_replayer(reason: str) -> list[dict]:
    """Ask a human to restart the market-data replayer. This does NOT restart anything:
    it files a request that an engineer must approve with agents/approve.py."""
    rid = f"req-{int(time.time())}"
    APPROVALS.parent.mkdir(exist_ok=True)
    with APPROVALS.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"id": rid, "action": "restart_replayer", "reason": reason,
                            "status": "pending", "ts": time.time()}) + "\n")
    return [{"id": rid, "status": "pending human approval"}]


if __name__ == "__main__":
    server.run()                                     # stdio transport by default

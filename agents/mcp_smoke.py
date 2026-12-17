"""Lab 6 · Step 2.2  Talk to the MCP server the way an agent would, without any LLM.
python -m agents.mcp_smoke
"""
import asyncio
import json
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


def show(result) -> str:
    """A list result may arrive as several content blocks (one per row): join them all."""
    parts = []
    for c in result.content:
        t = getattr(c, "text", "")
        try:
            parts.append(json.dumps(json.loads(t), ensure_ascii=False))
        except json.JSONDecodeError:
            parts.append(t)
    return "\n  ".join(parts)[:700]


async def main() -> None:
    params = StdioServerParameters(command=sys.executable, args=["-m", "agents.mcp_server"])
    async with stdio_client(params) as (r, w), ClientSession(r, w) as s:
        await s.initialize()
        tools = (await s.list_tools()).tools
        print("tools:", [t.name for t in tools])
        calls = [
            ("get_alerts", {}),
            ("get_metrics", {"name": "moves", "minutes": 390}),
            ("tail_log", {"lines": 5}),
            ("read_runbook", {}),
            ("run_sql", {"query": "select count(*) as n from inav"}),
            ("run_sql", {"query": "select * from client_blocks"}),        # boundary: must fail
            ("run_sql", {"query": "delete from alerts"}),                 # boundary: must be refused
            ("read_runbook", {"name": "../../runs/chaos_log"}),           # boundary: no path tricks
        ]
        for name, args in calls:
            print(f"\n> {name}({args})\n  {show(await s.call_tool(name, args))}")


if __name__ == "__main__":
    asyncio.run(main())

"""Lab 6 · Step 2.3  Triage agent: Claude + the MCP tools from step 2.2.

The model gets a generic question and the tool list - never the incident type or an order of steps.
It decides which tools to call, then must answer with JSON matching `Diagnosis`. If the JSON is
invalid it gets one chance to fix it. Read-only: it can suggest actions, never perform them.

Run from the project root:  python -m agents.triage
Needs ANTHROPIC_API_KEY in the environment (never in code).
"""
import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, ValidationError

MODEL = "claude-haiku-5-5"            # cheapest tier; check platform.claude.com/docs/en/models/overview
PRICE_IN, PRICE_OUT = 0.10, 0.50      # USD per million tokens, "from" prices on that page - verify there
MAX_TOOL_CALLS = 8
RUNS = Path("runs")

QUESTION = ("You are on call for the LABX ETF pricing desk. Look at today's alerts, investigate the "
            "most serious unresolved problem, and give your diagnosis.")

SYSTEM = """You are a read-only triage assistant for an ETF market-making desk's pricing system.

How the system works: a replayer streams minute prices for 20 constituent stocks and the LABX ETF
into a queue; the pricing service computes iNAV = (sum of shares x price + cash) / 50,000 on every
tick, quotes bid/ask around it, and raises alerts: STALE_PRICE, MISSING_CONSTITUENT (inputs),
PREMIUM_BREACH (LABX price vs iNAV over 25 bp), LATENCY_SPIKE (p99 processing latency over 50 ms).

Rules:
- Use the tools to gather evidence before concluding. Prefer the specific tools; use run_sql only
  when they don't cover what you need.
- Read the matching runbook before recommending actions.
- You cannot change anything. Never claim you restarted, fixed or edited something. Recommend
  actions for the human engineer instead. request_restart_replayer only files a request.
- Several alerts can be unrelated. Say which ones are not part of the main incident.
- Times in tool output marked "et" are US Eastern clock times.
- You have a limited tool budget. When it runs out, give your best diagnosis from the evidence you
  have, with a lower confidence if unsure, or incident_type "unknown". Never end without the JSON.
- Keep the JSON short: at most 6 evidence items and 6 actions, one sentence each.

When you are done, reply with ONLY a JSON object, no prose, with these keys:
incident_type: one of "feed_stall", "unapplied_split", "latency_spike", "market_dislocation", "unknown"
root_cause: one or two sentences
affected: the ticker or component affected
started_at_et: "HH:MM" when the problem started
evidence: list of short facts, each citing the tool and the number it showed
runbook: runbook name you followed, or null
immediate_actions: ordered list of what the human should do first
unrelated_alerts: list of alerts that are not part of this incident, with a few words why
confidence: number from 0 to 1
needs_human_action: true or false"""


class Diagnosis(BaseModel):
    incident_type: Literal["feed_stall", "unapplied_split", "latency_spike", "market_dislocation", "unknown"]
    root_cause: str
    affected: str
    started_at_et: str
    evidence: list[str] = Field(min_length=1)
    runbook: str | None
    immediate_actions: list[str] = Field(min_length=1)
    unrelated_alerts: list[str] = []
    confidence: float = Field(ge=0, le=1)
    needs_human_action: bool


def extract_json(text: str) -> str:
    """Models sometimes wrap JSON in ``` fences or a sentence; keep the outermost object."""
    start, end = text.find("{"), text.rfind("}")
    return text[start:end + 1] if start != -1 and end > start else text


async def investigate(client, call_tool, tools: list[dict], question: str = QUESTION,
                      model: str = MODEL, max_calls: int = MAX_TOOL_CALLS,
                      system: str = SYSTEM, schema: type[BaseModel] = Diagnosis) -> dict:
    """The agent loop. `call_tool(name, args) -> str` is injected, so tests can run it without MCP.
    system + schema make it reusable: the recon agent passes its own instructions and output model."""
    msgs = [{"role": "user", "content": question}]
    trace, tokens_in, tokens_out, fixed_once, first_error = [], 0, 0, False, None
    t0 = time.perf_counter()
    while True:
        tool_choice = {"type": "none"} if len(trace) >= max_calls else {"type": "auto"}
        resp = client.messages.create(model=model, system=system, tools=tools, tool_choice=tool_choice,
                                      max_tokens=4000, messages=msgs)
        stop_reason = getattr(resp, "stop_reason", None)   # "max_tokens" means the answer was cut off
        tokens_in += resp.usage.input_tokens
        tokens_out += resp.usage.output_tokens
        msgs.append({"role": "assistant", "content": resp.content})
        calls = [b for b in resp.content if b.type == "tool_use"]

        if calls:                                       # the model wants evidence: run its tools
            results = []
            for c in calls:
                if len(trace) >= max_calls:             # hard cap, even when one turn asks for several tools
                    results.append({"type": "tool_result", "tool_use_id": c.id, "is_error": True,
                                    "content": "Not run: tool budget used up."})
                    continue
                out = await call_tool(c.name, c.input)
                trace.append({"tool": c.name, "input": c.input, "chars": len(out)})
                results.append({"type": "tool_result", "tool_use_id": c.id, "content": out[:4000]})
            if len(trace) >= max_calls:                 # say so explicitly, or the model may refuse to answer
                results.append({"type": "text", "text": "Tool budget used up. Reply now with the JSON "
                                "diagnosis from the evidence you have; lower confidence or use 'unknown' if unsure."})
            msgs.append({"role": "user", "content": results})
            continue

        text = "".join(b.text for b in resp.content if b.type == "text")
        try:                                            # the model is done: validate its answer
            diagnosis = schema.model_validate_json(extract_json(text))
            break
        except ValidationError as e:
            if fixed_once:
                diagnosis = None
                break
            fixed_once = True
            first_error = f"stop_reason={stop_reason}; " + " | ".join(str(e).splitlines()[:4])[:600]
            msgs.append({"role": "user", "content": f"Your JSON did not validate:\n{e}\nReply with the corrected JSON only."})

    return {
        "model": model, "question": question,
        "diagnosis": diagnosis.model_dump() if diagnosis else None,
        "raw_final_text": None if diagnosis else text,
        "tool_calls": trace, "n_tool_calls": len(trace), "self_corrected": fixed_once, "first_error": first_error,
        "final_stop_reason": stop_reason,
        "seconds": round(time.perf_counter() - t0, 1),
        "tokens_in": tokens_in, "tokens_out": tokens_out,
        "est_cost_usd": round(tokens_in / 1e6 * PRICE_IN + tokens_out / 1e6 * PRICE_OUT, 4),
    }


async def run(question: str, model: str, system: str = SYSTEM, schema: type[BaseModel] = Diagnosis,
              max_calls: int = MAX_TOOL_CALLS) -> dict:
    from anthropic import Anthropic
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    params = StdioServerParameters(command=sys.executable, args=["-m", "agents.mcp_server"])
    async with stdio_client(params) as (r, w), ClientSession(r, w) as session:
        await session.initialize()
        tools = [{"name": t.name, "description": t.description or "",
                  "input_schema": getattr(t, "input_schema", None) or getattr(t, "inputSchema")}   # mcp 2.x / 1.x
                 for t in (await session.list_tools()).tools]

        async def call_tool(name: str, args: dict) -> str:
            res = await session.call_tool(name, args)
            return "\n".join(getattr(c, "text", "") for c in res.content)   # one block per row: join them

        return await investigate(Anthropic(), call_tool, tools, question, model, max_calls, system, schema)


def main() -> None:
    if not os.environ.get("ANTHROPIC_API_KEY", "").startswith("sk-ant-"):
        sys.exit("ANTHROPIC_API_KEY is not set in this window. Open a new PowerShell (after setx), "
                 "or run:  $env:ANTHROPIC_API_KEY = \"sk-ant-...\"")
    ap = argparse.ArgumentParser()
    ap.add_argument("question", nargs="?", default=QUESTION)
    ap.add_argument("--model", default=MODEL)
    a = ap.parse_args()
    result = asyncio.run(run(a.question, a.model))

    RUNS.mkdir(exist_ok=True)
    out = RUNS / f"triage_{int(time.time())}.json"
    out.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")

    print("tool calls:")
    for i, c in enumerate(result["tool_calls"], 1):
        print(f"  {i}. {c['tool']}({json.dumps(c['input'], ensure_ascii=False)[:90]})")
    print("\ndiagnosis:")
    print(json.dumps(result["diagnosis"], indent=2, ensure_ascii=False) if result["diagnosis"]
          else f"INVALID after one retry:\n{result['raw_final_text']}")
    print(f"\n{result['n_tool_calls']} tool calls · {result['seconds']} s · "
          f"{result['tokens_in']:,} in / {result['tokens_out']:,} out tokens · ~${result['est_cost_usd']}"
          f"{' · self-corrected JSON' if result['self_corrected'] else ''}\nsaved {out}")


if __name__ == "__main__":
    main()

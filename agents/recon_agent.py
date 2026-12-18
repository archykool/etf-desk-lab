"""Lab 4 + 6 · Step 2.9  Recon agent: explain today's breaks and draft the end-of-day report.

The SQL in recon/ finds the breaks; this agent only explains and prioritises them, using the same
read-only MCP tools and loop as the triage agent. The draft goes to reports/eod_<day>_draft.md.
Nothing is "sent" until a human approves it; the human's edits are logged as feedback.

python -m agents.recon_agent --day 2026-12-15             draft the report (one Claude call, ~1 cent)
(edit reports/eod_2026-12-15_draft.md by hand)
python -m agents.recon_agent --day 2026-12-15 --approve   publish it and record what you changed
"""
import argparse
import asyncio
import difflib
import json
import time
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from agents import triage

REPORTS = Path("reports")
FEEDBACK = Path("runs/recon_feedback.jsonl")

SYSTEM = """You are a read-only assistant to the engineer who signs off the LABX ETF desk's end-of-day
reconciliation. The breaks were already found by SQL; your job is to explain and prioritise them.

Steps: call get_recon_breaks, then read_runbook('recon_breaks'), then answer. Use other tools only
if a break needs more context (for example run_sql on today's alerts for the same ticker).
You cannot see trade bookings, the custodian's records or the administrator's prices, so anything
that depends on them goes into open_questions, not into the facts. Never claim you fixed or sent anything.

Reply with ONLY a JSON object with keys:
day, headline (one sentence: break count by priority and whether tomorrow's open is blocked),
blocks_tomorrow_open (true/false),
breaks: list of {kind, item, reason, priority (1-3), likely_cause, action, owner, deadline},
open_questions: list of things the engineer must confirm,
needs_human_sign_off: true"""


class Break(BaseModel):
    kind: Literal["POSITION", "BASKET", "NAV"]
    item: str
    reason: str
    priority: int = Field(ge=1, le=3)
    likely_cause: str
    action: str
    owner: str
    deadline: str


class EODReport(BaseModel):
    day: str
    headline: str
    blocks_tomorrow_open: bool
    breaks: list[Break]
    open_questions: list[str] = []
    needs_human_sign_off: bool


def to_markdown(r: dict) -> str:
    lines = [f"# LABX end-of-day reconciliation - {r['day']}", "",
             f"**{r['headline']}**", "",
             f"Blocks tomorrow's open: **{'YES' if r['blocks_tomorrow_open'] else 'no'}**", "",
             "| P | kind | item | reason | likely cause | action | owner | deadline |",
             "|---|---|---|---|---|---|---|---|"]
    for b in sorted(r["breaks"], key=lambda b: b["priority"]):
        lines.append(f"| {b['priority']} | {b['kind']} | {b['item']} | {b['reason']} | {b['likely_cause']} "
                     f"| {b['action']} | {b['owner']} | {b['deadline']} |")
    if r["open_questions"]:
        lines += ["", "## Open questions for the engineer", ""] + [f"- {q}" for q in r["open_questions"]]
    lines += ["", "---", "_Draft by recon agent (read-only). Not sent until approved by an engineer._", ""]
    return "\n".join(lines)


def draft(day: str) -> None:
    question = f"Draft the end-of-day reconciliation report for {day}."
    result = asyncio.run(triage.run(question, triage.MODEL, system=SYSTEM, schema=EODReport, max_calls=6))
    REPORTS.mkdir(exist_ok=True)
    Path(f"runs/recon_agent_{day}.json").write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    if not result["diagnosis"]:
        print(f"INVALID report after one retry ({result.get('first_error')}). Raw text saved in runs/.")
        return
    path = REPORTS / f"eod_{day}_draft.md"
    path.write_text(to_markdown(result["diagnosis"]), encoding="utf-8")
    print(path.read_text(encoding="utf-8"))
    print(f"{result['n_tool_calls']} tool calls · {result['seconds']} s · ~${result['est_cost_usd']}")
    print(f"draft saved: {path}\nreview and edit it, then run with --approve")


def approve(day: str) -> None:
    src, dst = REPORTS / f"eod_{day}_draft.md", REPORTS / f"eod_{day}.md"
    agent_md = to_markdown(json.loads(Path(f"runs/recon_agent_{day}.json").read_text(encoding="utf-8"))["diagnosis"])
    final_md = src.read_text(encoding="utf-8").replace(
        "_Draft by recon agent (read-only). Not sent until approved by an engineer._",
        f"_Drafted by recon agent, reviewed and approved by engineer at {time.strftime('%Y-%m-%d %H:%M')}._")
    dst.write_text(final_md, encoding="utf-8")
    diff = [d for d in difflib.unified_diff(agent_md.splitlines(), final_md.splitlines(), lineterm="", n=0)
            if d.startswith(("+", "-")) and not d.startswith(("+++", "---")) and "_Draft" not in d
            and "_Drafted" not in d]
    FEEDBACK.parent.mkdir(exist_ok=True)
    with FEEDBACK.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"day": day, "ts": time.time(), "lines_changed": len(diff), "diff": diff},
                           ensure_ascii=False) + "\n")
    print(f"published {dst}  ·  {len(diff)} line(s) changed by the engineer, logged to {FEEDBACK}")
    for d in diff:
        print("  " + d[:160])


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--day", default="2026-12-15")
    ap.add_argument("--approve", action="store_true")
    a = ap.parse_args()
    approve(a.day) if a.approve else draft(a.day)

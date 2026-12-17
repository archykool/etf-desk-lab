"""The agent loop with a scripted fake model: no API key, no cost, same result every time."""
import asyncio
import json
from types import SimpleNamespace as NS

from agents.triage import investigate

GOOD = {"incident_type": "unapplied_split", "root_cause": "NVDA split not applied to the basket.",
        "affected": "NVDA", "started_at_et": "11:30", "evidence": ["get_metrics moves: NVDA ratio 9.999 at 11:30"],
        "runbook": "unapplied_split", "immediate_actions": ["Pull LABX quotes"], "unrelated_alerts": [],
        "confidence": 0.9, "needs_human_action": True}


def text(t):
    return NS(type="text", text=t)


def tool(name, args, i):
    return NS(type="tool_use", name=name, input=args, id=f"t{i}")


class FakeClient:
    """Returns the scripted responses in order and records what it was sent."""
    def __init__(self, script):
        self.script, self.sent = list(script), []
        self.messages = self

    def create(self, **kw):
        self.sent.append(kw)
        return NS(content=self.script.pop(0), usage=NS(input_tokens=100, output_tokens=20))


async def fake_call_tool(name, args):
    return json.dumps({"tool": name, "ok": True})


def run(script, **kw):
    client = FakeClient(script)
    return asyncio.run(investigate(client, fake_call_tool, tools=[], **kw)), client


def test_tool_then_answer():
    r, _ = run([[tool("get_alerts", {}, 1)], [tool("get_metrics", {"name": "moves"}, 2)], [text(json.dumps(GOOD))]])
    assert r["n_tool_calls"] == 2
    assert r["diagnosis"]["incident_type"] == "unapplied_split"
    assert r["tokens_in"] == 300


def test_bad_json_gets_one_retry():
    r, client = run([[text("I think it's a split.")], [text("```json\n" + json.dumps(GOOD) + "\n```")]])
    assert r["self_corrected"] and r["diagnosis"] is not None
    sent = client.sent[-1]["messages"]                  # the same list keeps growing, so search it
    assert any(isinstance(m["content"], str) and "did not validate" in m["content"] for m in sent)


def test_gives_up_after_second_bad_answer():
    bad = dict(GOOD, incident_type="cosmic_rays")
    r, _ = run([[text(json.dumps(bad))], [text(json.dumps(bad))]])
    assert r["diagnosis"] is None and r["raw_final_text"]


def test_tool_budget_forces_an_answer():
    script = [[tool("get_alerts", {}, i)] for i in range(3)] + [[text(json.dumps(GOOD))]]
    r, client = run(script, max_calls=3)
    assert client.sent[-1]["tool_choice"] == {"type": "none"}
    assert r["n_tool_calls"] == 3


def test_hard_cap_when_one_turn_asks_for_many_tools():
    many = [tool("get_metrics", {"name": n}, i) for i, n in enumerate(["latency", "premium", "staleness", "moves"])]
    r, client = run([[tool("get_alerts", {}, 9)], many, [text(json.dumps(GOOD))]], max_calls=3)
    assert r["n_tool_calls"] == 3                       # 1 + 2 of the 4; the other 2 were not run
    last_user = client.sent[-1]["messages"][-2]["content"]
    assert sum(b.get("is_error", False) for b in last_user if b["type"] == "tool_result") == 2
    assert any(b["type"] == "text" and "budget used up" in b["text"] for b in last_user)


def test_records_why_validation_failed():
    bad = dict(GOOD)
    del bad["affected"]
    r, _ = run([[text(json.dumps(bad))], [text(json.dumps(GOOD))]])
    assert "affected" in r["first_error"]

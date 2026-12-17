"""Show why the INVALID eval runs failed."""
import json

for i in (5, 6, 7):
    r = json.load(open(f"runs/eval_triage_{i}.json", encoding="utf-8"))
    print(f"=== run {i}: {r['n_tool_calls']} tool calls")
    print("first_error:", r["first_error"])
    print("tools:", [c["tool"] for c in r["tool_calls"]])
    print("final text:", (r["raw_final_text"] or "")[:800])
    print()

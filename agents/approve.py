"""Lab 6 · Step 2.2  The human side of the one write action.

python -m agents.approve            list pending requests
python -m agents.approve req-123    approve one (then you restart the replayer yourself)
"""
import json
import sys
from pathlib import Path

APPROVALS = Path("runs/approvals.jsonl")


def load() -> list[dict]:
    if not APPROVALS.exists():
        return []
    return [json.loads(x) for x in APPROVALS.read_text(encoding="utf-8").splitlines() if x.strip()]


def main(argv: list[str]) -> None:
    reqs = load()
    if not argv:
        pending = [r for r in reqs if r["status"] == "pending"]
        print(f"{len(pending)} pending" if pending else "no pending requests")
        for r in pending:
            print(f"  {r['id']}  {r['action']}  reason: {r['reason']}")
        return
    for r in reqs:
        if r["id"] == argv[0] and r["status"] == "pending":
            r["status"] = "approved"
            APPROVALS.write_text("".join(json.dumps(x) + "\n" for x in reqs), encoding="utf-8")
            print(f"approved {r['id']}. Now restart the replayer yourself and confirm the alert clears.")
            return
    print(f"no pending request {argv[0]!r}")


if __name__ == "__main__":
    main(sys.argv[1:])

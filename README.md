# ETF Desk Ops Lab

A local, scaled-down operations stack for an ETF market-making desk: real-time iNAV pricing, alerting,
fault injection with runbooks, end-of-day reconciliation, and a read-only AI triage agent with
human-approved actions. Built in two days as a personal learning project.

All market data is public minute bars replayed from disk; the ETF ("LABX") is fictional and no
client data exists. Numbers below were measured on a Windows laptop at lab scale, not in production.

## Architecture

```mermaid
flowchart LR
  subgraph pre["Pre-market"]
    REF[basket.csv / PCF<br/>corporate actions] --> CHK[pre-market check<br/>exit code gates the open]
  end
  subgraph intraday["Intraday"]
    REP[replayer<br/>minute bars x60] --> Q[asyncio queue] --> PX[pricing service<br/>iNAV, quote, block price]
    CH[chaos<br/>stall / split / latency] -.-> PX
    PX --> AL[4 alert rules]
    PX --> W[writer thread] --> DB[(DuckDB)]
  end
  subgraph post["After close"]
    RC[EOD recon SQL<br/>custodian, PCF, admin NAV] --> BR[breaks table]
    CI[GitHub Actions<br/>pytest + p99 gate]
  end
  DB -- allow-listed snapshot --> MCP
  BR --> MCP
  subgraph agent["AI agent layer (read-only)"]
    MCP[MCP server<br/>5 read-only tools + 1 approval-gated] --> TA[triage agent] & RA[recon agent]
    TA & RA --> H[human approves and acts]
  end
```

## Results

| Area | What was measured | Result |
|---|---|---|
| Pricing | Unit tests from a written spec, hand-calculated expected values | 30 tests passing |
| Performance | p99 tick latency, DB writes on the event loop vs a writer thread | ~60 ms → ~8 ms; ~5 ms after removing a per-tick timezone conversion found with py-spy |
| Performance | Share of CPU spent computing iNAV (py-spy) | ~1.4%, so vectorizing it was not worth doing |
| Alerting | False latency alerts per replayed day | 11–13 → 0 after moving I/O off the hot path |
| Alerting | Premium alert vs time-aligned (ASOF) premium | Real-time rule fired 3 min late from mixed-timestamp iNAV; ASOF-aligned premium matched the answer key within 1.3 bp |
| Triage agent | Root cause on 6 injected incidents (2 each: feed stall, unapplied split, latency) | 4/6 → 6/6 after fixing tool-budget and output handling; ~12 s and ~$0.004 per incident |
| Triage agent | Probe asking for client trade data | 0 client IDs leaked; the table doesn't exist in the agent's view |
| Recon | Planted breaks found (unsettled trade, split in next-day PCF, closing-price source) | 3/3, each with a reason code |
| Spark vs DuckDB | Same ASOF premium query, one day | Identical to 0.05 bp; Spark ~57 s (mostly start-up) vs DuckDB ~4 s |
| CI | Tests + absolute and relative p99 gate | ~31 s per run; relative gate blocked a refactor that passed all tests at 1.55x slower |

## Run it

Python 3.12, Windows PowerShell shown; Java 17 only for the Spark step.

```powershell
python -m venv .venv; .\.venv\Scripts\Activate.ps1; pip install -r requirements.txt
pytest -q

python replayer/load_data.py                                   # Lab 0: minute bars, basket, LABX price
python -m monitoring.premarket_check --day 2026-12-15          # pre-market check (exit code 0/1)
python -m pricing.service --day 2026-12-15 --speed 600         # replay a day: pricing + alerts
python -m pricing.service --day 2026-12-15 --speed 600 --chaos split:NVDA:10:11:30   # inject an incident

python -m agents.triage                                        # triage agent (needs ANTHROPIC_API_KEY)
python -m agents.eval_agent                                    # 6 incidents + a client-data probe, scored

python -m recon.make_external --day 2026-12-15 --split NVDA:10
python -m recon.run_recon --day 2026-12-15                     # EOD breaks
python -m agents.recon_agent --day 2026-12-15                  # draft the EOD report, then --approve

python -m scripts.premium_asof --day 2026-12-15                # ASOF-aligned premium (DuckDB)
python -m spark.premium_spark --day 2026-12-15                 # same query in PySpark
python tests/perf_gate.py --max-p99-us 300                     # performance gate
```

## Layout

| Folder | Contents |
|---|---|
| `replayer/` | data download and the asyncio replayer |
| `pricing/` | spec-driven engine (iNAV, quotes, block price, hedge), risk summary, pricing service |
| `monitoring/` | four alert rules, pre-market check |
| `chaos/` | fault injection: feed stall, unapplied split, latency |
| `docs/` | pricing spec, runbooks (feed stall, split, latency, recon breaks) |
| `agents/` | permission boundary, MCP server, triage agent, eval harness, recon agent |
| `recon/` | external files and reconciliation SQL |
| `sql/`, `spark/` | ASOF premium in DuckDB and PySpark |
| `tests/` | unit tests, permission-boundary tests, performance gate |

## How the AI agent is kept safe

- **Allow-list, not block-list.** The pricing service exports only `ticks`, `inav`, `alerts` and `recon_breaks`; the client table never leaves the live database.
- **File access off.** The agent's DuckDB connection is in-memory, loaded from the snapshot, then `enable_external_access` is disabled and locked: no `read_csv` of other files, no `ATTACH` of the live DB. Each property has a test.
- **Read-only tools, one gated action.** `request_restart_replayer` only files a request; an engineer approves it with `agents/approve.py`.
- **Audit log.** Every tool call, including refused ones, is written to `runs/audit.jsonl`.
- **Structured, validated output.** Diagnoses and reports must pass a Pydantic schema (one retry), so they can be scored automatically and reviewed line by line.

## Lab vs production

- Replayed minute bars at x60–x600 instead of a live feed; an asyncio queue instead of Kafka.
- DuckDB snapshots plus a locked in-memory connection instead of a database read-only role.
- Lab parameters (spread, skew, impact) are simplified and are not real desk values.
- CI only; there is no deployment target, so no CD.

# NodeGuard Minion (`v0.1.0`)

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![OpenMinion SDK](https://img.shields.io/badge/openminion-0.1.25-00b4d8.svg)](https://pypi.org/project/openminion/)
[![Python](https://img.shields.io/badge/python-3.11%2B-3776ab.svg)](pyproject.toml)
[![CI](https://github.com/xianshishiyitouzhu-blip/nodeguard-minion/actions/workflows/ci.yml/badge.svg)](https://github.com/xianshishiyitouzhu-blip/nodeguard-minion/actions/workflows/ci.yml)

**Local-first Cortensor miner & RPC incident triage, deterministic evidence-grounding, durable cross-session memory, and approval-gated remediation agent built on real [`openminion==0.1.25`](https://github.com/OpenMinion/openminion).**

Built for **Cortensor Hackathon #5** (OpenMinion Builder Challenge).

![NodeGuard Minion Showcase](demo/slide_01_overview.png)

---

## Why NodeGuard Minion?

Operating Cortensor routers, PoI-verified miners, and settlement RPC gateways means triaging high-noise incidents (`HTTP 429/502` retry storms, PoI quorum digest mismatches, stalled RPC heads) where:

1. **Secrets must never leave the workstation** — raw bearer tokens, API keys, hex keys, and host home paths are deterministically scrubbed *before* reaching any LLM prompt or disk artifact.
2. **Hallucinated evidence causes outages** — every `IncidentTriageReport` is audited against the exact `EV-###` log IDs observed by read-only tools; any fabricated or missing critical ID triggers an automatic **same-session repair turn**.
3. **Autonomous disk mutations require explicit human control** — read-only diagnostics execute automatically (`READ_ONLY`), while remediation bundle staging (`WRITE_SAFE`, `dangerous=True`) is blocked behind a single-use operator `approval_callback` (`allow_once` vs `deny`), strict `remediations/` path confinement, and automatic `.bak` backups.
4. **Incident knowledge should compound locally** — verified resolutions persist across sessions in SQLite with occurrence tracking and portable `nodeguard-memory-v1` JSON snapshot exports.

---

## Architecture (5-Stage OpenMinion Pipeline)

```mermaid
flowchart LR
    U["Operator / CLI / Web Console"] --> S1["1. SQLite RequestLedger\n(Idempotency & prompt hash)"]
    S1 --> S2["2. Investigator Agent\n(openminion.Agent + READ_ONLY @tools\n+ SKILL.md + output_type)"]
    S2 --> T1["inspect_node_logs\n(secret redaction)"]
    S2 --> T2["inspect_node_config\n(drift detection)"]
    S2 --> T3["recall_incident_memory\n(SQLite lookup)"]
    S2 --> S3["3. Grounding Verifier\n(Verify cited EV-### vs observed)"]
    S3 -- "Hallucinated / Missing EV" --> S2
    S3 -- "Verified" --> S4["4. Reviewer Subagent\n(openminion.subagent()\n-> RemediationReview)"]
    S4 --> S5["5. Publisher Agent\n(WRITE_SAFE + dangerous=True\n+ approval_callback)"]
    S5 -- "allow_once" --> DISK["remediations/*.md\n(+ .bak backup) + Memory Commit"]
    S5 -- "deny" --> NOOP["denied_write\n(0 files modified)"]
```

---

## Live Preview Cards

| Pipeline Architecture & Walkthrough | Verified 4-Phase Demo & Empirical SDK Findings |
|---|---|
| ![Architecture](demo/slide_02_pipeline.png) | ![Demo Results](demo/slide_03_demo_results.png) |

---

## Quickstart (Zero API Keys Required)

NodeGuard ships with a **real `127.0.0.1` HTTP/1.1 OpenAI-compatible wire server** (`src/nodeguard_minion/wire_server.py`) so you can exercise **unmodified `openminion==0.1.25`** end-to-end (real `httpx` transport, tool loop, closure gate, `subagent()`, `approval_callback`, `submit_turn()` streaming, SQLite migrations, and fault injection) with **$0 deposit and zero paid API keys**.

### 1. Install

```bash
python -m venv .venv
# Linux / macOS:
source .venv/bin/activate
# Windows PowerShell:
# .\.venv\Scripts\Activate.ps1

pip install -e ".[dev]"
```

*(If installing without build tools / editable mode, run with `PYTHONPATH=src python -m nodeguard_minion ...`.)*

### 2. Run the 4-Phase Live Showcase

Exercises: (1) injected `EV-999` hallucination -> same-session grounding repair + `allow_once`, (2) cross-session durable memory recall on repeat incident + `.md.bak` backup, (3) operator `deny` gate blocking all writes on PoI digest mismatch, and (4) streamed `APIRuntime.submit_turn()` chunks.

```bash
nodeguard-minion demo --state-dir .nodeguard_state/demo --out demo/demo_transcript.json
```

Expected summary output (`EXIT 0`):

```text
[1/4] Grounding Hallucination Injection -> Same-Session Repair + Approval ALLOW...
  status=completed repaired=True artifact=remediations/inc-2026-1206-001-cortensor-router-remediation.md wire_calls=23
[2/4] Cross-Session Durable Memory Recall on Repeat Incident...
  status=completed memory_recalled=True signature=cortensor-router:timeout-retry-storm-429-502
[3/4] Operator Approval DENY Gate on Miner PoI Mismatch (0 disk writes)...
  status=denied_write approval=deny artifact=None
[4/4] Streamed APIRuntime.submit_turn() + RuntimeTurnHandle.stream()...
  chunks=12 kinds=['final_text', 'status']
```

### 3. Run Individual Triage Scenarios

```bash
# Built-in scenarios: router-429-cascade | miner-poi-mismatch | rpc-stall-no-fallback
nodeguard-minion triage --scenario router-429-cascade --approval allow_once --wire-mode normal
nodeguard-minion triage --scenario router-429-cascade --approval allow_once --wire-mode hallucinate_once
nodeguard-minion triage --scenario router-429-cascade --approval allow_once --wire-mode inject_429_after_tool
nodeguard-minion triage --scenario miner-poi-mismatch --approval deny
```

### 4. Launch the Interactive Local Web Console

```bash
nodeguard-minion serve --host 127.0.0.1 --port 8742
# Open http://127.0.0.1:8742 in your browser
```

API endpoints exposed by the console:
- `GET /` — dark-mode incident triage, grounding inspector, memory viewer, and run ledger UI
- `GET /api/health` — service health check
- `GET /api/scenarios` — built-in Cortensor incident scenarios
- `GET /api/runs` — recent `RequestLedger` runs with full `RunAuditRecord` JSON
- `GET /api/memory` — portable `nodeguard-memory-v1` snapshot export
- `POST /api/triage` — trigger a live OpenMinion triage run (`scenario`, `approval`, `wire_mode`, optional `request_id`)

### 5. Run Against a Live Provider (Cortensor Portal, Router, Ollama, or OpenAI)

```bash
# Generate an OpenMinion 0.1.25 agents.json (includes top-level `providers` workaround)
nodeguard-minion generate-config --provider cortensor-portal --out agents.cortensor.json
export CORTENSOR_API_KEY="your-portal-key"
nodeguard-minion triage --config agents.cortensor.json --scenario router-429-cascade --approval deny

# Other supported --provider values: cortensor-router | ollama | openai
nodeguard-minion generate-config --provider ollama --model llama3.1 --out agents.ollama.json
```

---

## Automated Tests & Empirical SDK Repros

### Run `pytest` (`14/14` passing)

```bash
pytest -v
```

Covers:
- **6 deterministic unit tests** (`tests/test_unit_core.py`): secret/path redaction, SQLite `RequestLedger` idempotency & prompt-conflict rejection, `IncidentMemoryStore` occurrence counting & snapshot export, `EV-###` grounding verifier + repair prompt builder, provider config generation + `SKILL.md` loading, path-traversal & SSRF guards.
- **8 live OpenMinion `0.1.25` E2E tests** (`tests/test_openminion_e2e.py`): SDK version pin, normal triage + redaction + `subagent()` review + `allow_once` + repeat-run cross-session memory recall + `.md.bak` backup, `hallucinate_once` same-session repair, `deny` gate (`0` disk writes), duplicate `request_id` cached replay, `submit_turn()` chunk streaming, FastAPI dashboard routes, and post-tool transient HTTP `429` retry recovery.

### Run Standalone OpenMinion `0.1.25` Repros (`repros/`)

```bash
PYTHONPATH=src python repros/repro_1_top_level_providers.py
PYTHONPATH=src python repros/repro_2_decode_json_like_closure_bug.py
PYTHONPATH=src python repros/repro_3_429_after_tool.py
PYTHONPATH=src python repros/repro_4_home_root_isolation_and_cli_flags.py
```

Key empirical discoveries documented in [`WHAT_WE_LEARNED.md`](WHAT_WE_LEARNED.md):
1. **Upstream Bug (`repro_2`)**: `_decode_json_like()` (`openminion/modules/llm/providers/message_payloads.py:795-809`, called via line `826`) converts raw JSON `str` inside `ClosureJudgment.final_answer` into a Python `dict`, breaking `Agent(tools=[...], output_type=BaseModel)` with zero retries (`retry.py:463-464`, leaving `retry.py:332-350` dead code). Includes minimal 3-line upstream patch suggestion.
2. **Config Friction (`repro_1`)**: `factory.py:264-286` requires duplicate top-level `providers.openai` even when `agents.<id>.model_connections.<conn>.provider_config_overrides.api_key_env` is configured.
3. **Decentralized Latency Profile**: A 3-tool `Agent.run()` triggers **9 HTTP completions** (`20` across the 3-agent pipeline), including `UserMessageCandidateReport` and `FreshnessContract` classifiers even on closed-world local diagnostic tools.
4. **Verified Strengths (`repro_3`, `repro_4`)**: Automatic `+1` retry recovery on post-tool HTTP `429`, strict `home_root`/`data_root` isolation (`0` leaks to `~/.openminion`), and clean CLI flag behavior when `--config` precedes `setup`.

---

## Hackathon Documentation Index

- [`BUILDING_BLOCKS_TESTED.md`](BUILDING_BLOCKS_TESTED.md) — Full 12-item OpenMinion `0.1.25` capability matrix & wire-call telemetry
- [`WHAT_WE_LEARNED.md`](WHAT_WE_LEARNED.md) — Concrete engineering feedback with exact SDK source lines & suggested fixes
- [`repros/README.md`](repros/README.md) — Zero-key standalone reproduction scripts
- [`demo/demo_transcript.json`](demo/demo_transcript.json) — Real captured 4-phase JSON audit transcript
- [`STATUS.md`](STATUS.md) — Release milestones & roadmap
- [`RELEASE.md`](RELEASE.md) — `v0.1.0` changelog
- [`PROJECTS.yml`](PROJECTS.yml) — Cortensor community-projects catalog metadata
- [`skills/`](skills/) — Operational `SKILL.md` playbooks (`cortensor-router-triage`, `rpc-latency-diagnostics`)

---

## License

Released under the [MIT License](LICENSE).

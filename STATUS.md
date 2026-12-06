# Project Status — NodeGuard Minion (`v0.1.0`)

- **Current Version**: `0.1.0`
- **Status**: Active — Cortensor Hackathon #5 Builder Release
- **OpenMinion SDK Verified**: `openminion==0.1.25` (declared `openminion>=0.1.24,<0.2`)
- **License**: MIT

## Completed Milestones
- [x] Provider-neutral `APIRuntime` integration (`cortensor-portal`, `cortensor-router`, `ollama`, `openai`, plus zero-key local OpenAI-compatible wire server for deterministic E2E & CI verification).
- [x] Strict read-only (`inspect_node_logs`, `inspect_node_config`, `probe_rpc_endpoint`, `recall_incident_memory`) vs. approval-gated mutating (`write_remediation_bundle`) `@tool` boundary with automatic secret/path redaction and `.bak` backup creation.
- [x] Structured Pydantic `IncidentTriageReport` synthesis with deterministic `EV-###` evidence grounding audit and automatic same-session repair turn when hallucinated/missing evidence is detected.
- [x] Bounded subagent delegation (`subagent()`) for independent blast-radius and rollback review prior to staging remediation bundles.
- [x] Streamed turn execution (`APIRuntime.submit_turn()`, `RuntimeTurnHandle.stream()`, `handle.resolve_approval()`) tested across both `allow_once` and `deny` paths.
- [x] Durable SQLite request-idempotency ledger + cross-session incident memory store with portable JSON snapshot export.
- [x] Two OpenMinion `SKILL.md` operational playbooks (`cortensor-router-triage`, `rpc-latency-diagnostics`).
- [x] Interactive local FastAPI Web Console + Rich CLI + automated `pytest` test suite + standalone SDK diagnostic repros (`repros/`).

## Roadmap
- Live Cortensor Portal (`oss-20b` / `gemma4`) benchmark suite once Portal API quota is provisioned.
- Optional read-only Prometheus/OpenTelemetry scraper tool for live `cortensord` miner fleet telemetry.
- Signed `MemoryBundle` export/import sync across multiple operator workstations.

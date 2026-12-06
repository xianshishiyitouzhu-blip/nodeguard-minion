# OpenMinion `0.1.25` Building Blocks Tested

Every row below reflects **live, unmodified execution against `openminion==0.1.25`** on Python `3.14.7` (Windows 11) and verified automatically in CI over Python `3.12` (Ubuntu) using a real localhost TCP/HTTP `/v1/chat/completions` wire server (`src/nodeguard_minion/wire_server.py`) with **zero mocked SDK internals**.

## Verification Matrix

| # | Building Block | OpenMinion `0.1.25` Symbols Exercised | NodeGuard Implementation | Verdict | Live Evidence / Notes |
|---|---|---|---|---|---|
| 1 | **Runtime Lifecycle & Isolation** | `APIRuntime.from_config_path(..., home_root=..., data_root=...)`, `runtime.close()` | `src/nodeguard_minion/runtime.py` | **PASS w/ FRICTION** | `repro_4` confirms **12** runtime files written inside isolated `home_root`/`data_root` and **`0` leaked writes** to `~/.openminion`. Friction: `factory.py:264-286` requires top-level `providers.openai` even when per-agent `model_connections.<conn>.provider_config_overrides.api_key_env` is set (`repro_1`). |
| 2 | **Agent Execution Loop** | `Agent(name=..., runtime=..., agent_id=..., session_id=..., instructions=..., tools=..., output_type=...)`, `Agent.run(...)`, context-manager cleanup | `src/nodeguard_minion/pipeline.py` | **PASS** | Context manager registers/unregisters scoped `@tool` specs cleanly across 3 distinct agent roles (`investigator`, `remediation-reviewer`, `publisher`) sharing one `APIRuntime`. |
| 3 | **Structured Outputs (`output_type`)** | `output_type=IncidentTriageReport`, `output_type=RemediationReview`, `AgentOutputValidationError`, `_extract_json_object()` | `src/nodeguard_minion/models.py`, `pipeline.py` | **PASS w/ WORKAROUND** | Works seamlessly on no-tool agents (`RemediationReview`). When combined with `tools=[...]`, raw JSON inside `ClosureJudgment.final_answer` triggers `_decode_json_like()` bug in `message_payloads.py:795-809` (`repro_2`). Markdown-fenced JSON (` ```json ... ``` `) passes cleanly via `api/agent.py:265` `_extract_json_object()`. |
| 4 | **Custom `@tool` Read/Write Separation** | `@tool(min_scope="READ_ONLY", idempotent=True)` vs `@tool(min_scope="WRITE_SAFE", idempotent=False, dangerous=True)` | `src/nodeguard_minion/tools.py` | **PASS** | Valid scopes on `0.1.25`: `READ_ONLY`, `WRITE_SAFE`, `POWER_USER`, `UI_AUTOMATION`. Read tools auto-execute under `allow_read_only_without_prompt=True`; mutating `write_remediation_bundle` always pauses for confirmation. Tool payloads arrive double-escaped inside `{"status":"success","outputs":{"data":"..."}}`. |
| 5 | **Permissions & Operator Approval Gate** | `action_policy` (`default_action="require_confirm"`), `approval_callback(tool_name, args, approval_id) -> bool` | `pipeline.py` (`make_operator_approval_callback`) | **PASS** | Verified **both** single-use `allow_once` (writes staged file + `.md.bak` on repeat) **and** `deny` (`status="denied_write"`, `0` files created in `remediations/`). Single-use allowance rejects unexpected tool names or second write attempts. |
| 6 | **Sessions & Same-Session Repair** | Shared `session_id` across Turn 1 (triage) and Turn 2 (grounding repair) on `investigator.run(...)` | `pipeline.py`, `grounding.py` | **PASS** | `hallucinate_once` injects fabricated `EV-999` on Turn 1; deterministic audit catches it and triggers a same-session repair turn (`repaired_after_grounding=True`, `wire_requests_count=23` vs `20`), removing `EV-999` and verifying `EV-102/103/104`. |
| 7 | **Bounded Subagent Delegation** | `subagent(parent, name=..., instructions=..., output_type=RemediationReview, timeout_seconds=...)` | `pipeline.py` (Stage 4) | **PASS** | Spawns tool-less independent blast-radius reviewer inheriting parent runtime. Returns validated `RemediationReview(approved_for_staging=True, blast_radius="LOW", rollback_verified=True)`. |
| 8 | **Streamed Turns (`submit_turn`)** | `APIRuntime.submit_turn(payload=...)`, `RuntimeTurnHandle.stream()`, `TurnChunk`, `handle.resolve_approval(...)`, `handle.result(timeout_s=...)` | `pipeline.py` (`run_streamed_runtime_turn`) | **PASS** | Verified live streaming yielding `12` `TurnChunk` events (`chunk_kinds=['final_text', 'status']`) and clean `TurnResponse.final_text` extraction. |
| 9 | **Skills (`SKILL.md` Playbooks)** | OpenMinion workspace skill format (`skills/<name>/SKILL.md`) | `skills/cortensor-router-triage/SKILL.md`, `skills/rpc-latency-diagnostics/SKILL.md` | **PASS** | Loaded cleanly by `load_skill_playbooks()` and referenced in `Agent` instructions. Optional `module_configs.skills.paths` hook exposed by `build_agents_config()`. |
| 10 | **Durable Memory & Idempotency** | OpenMinion SQLite session/memory migrations (`v1_baseline`–`v10_capture_bundle_receipts`) + app-owned `RequestLedger` & `IncidentMemoryStore` | `src/nodeguard_minion/domain.py` | **PASS** | OpenMinion automatically applies all 10 SQLite migrations in `data_root`. App-owned SQLite stores add strict prompt-hash idempotency, occurrence counting (`1 -> 2`), and portable `nodeguard-memory-v1` JSON snapshots. Explicit connection closing eliminates Windows `[WinError 32]` file locks. |
| 11 | **Transient Provider Retry (`HTTP 429`)** | OpenAI-compatible HTTP adapter retry handling on post-tool `429 rate_limit_exceeded` | `wire_server.py` (`inject_429_after_tool`), `repro_3` | **PASS** | Injected `429` immediately after `inspect_node_logs` completes is automatically retried (`21` HTTP calls vs `20` baseline) and completes with `status="completed"` and intact evidence. |
| 12 | **CLI Setup & Provider Discovery** | `openminion --config <path> setup --list-providers` | `repros/repro_4_home_root_isolation_and_cli_flags.py` | **FRICTION** | Works cleanly (`exit 0`, `127` lines) when `--config` precedes `setup`; placing `--config` after `setup` exits with argparse code `2`. |

## Measured Wire-Protocol Fan-Out (`openminion==0.1.25`)

Observed during `demo` execution (`demo/demo_transcript.json`) against real `LocalWireProviderServer`:

| Demo Phase | Scenario | Mode / Decision | Total HTTP `/v1/chat/completions` Calls | Outcome |
|---|---|---|---|---|
| Phase 1 | `router-429-cascade` (`INC-2026-1206-001`) | `hallucinate_once` + `allow_once` | **23** | `completed`, `repaired_after_grounding=True`, wrote `remediations/inc-2026-1206-001-cortensor-router-remediation.md` |
| Phase 2 | `router-429-cascade` (`INC-2026-1206-001`) | `normal` + `allow_once` (repeat) | **20** | `completed`, `memory_recalled=True`, `triage.memory_match=True`, created `.md.bak` |
| Phase 3 | `miner-poi-mismatch` (`INC-2026-1206-002`) | `normal` + `deny` | **15** | `denied_write`, `approval_decision="deny"`, **`0` files written** |
| Phase 4 | `rpc-stall-no-fallback` review | `submit_turn()` stream | — | `12` streamed chunks (`['final_text', 'status']`) |
| Fault Test (`repro_3`) | `router-429-cascade` | `inject_429_after_tool` + `allow_once` | **21** (`+1` retry) | `completed` cleanly after transient 429 |

## Provider Configs Generated & Supported

- `cortensor-portal` (`https://api.cortensor.app/v1`, `oss-20b`, `CORTENSOR_API_KEY`, `provider_identity` = `cortensor` / `openai_chat`)
- `cortensor-router` (`http://127.0.0.1:8080/api/v2/completions`, `gpt-oss-20b`, `CORTENSOR_API_KEY`)
- `ollama` (`http://127.0.0.1:11434`, `llama3.1`)
- `openai` (`https://api.openai.com/v1`, `gpt-4.1-mini`, `OPENAI_API_KEY`)
- `local-wire` (built-in `127.0.0.1:0` HTTP/1.1 OpenAI-compatible server for zero-key deterministic testing)

> Note: Live remote Cortensor Portal (`oss-20b`) calls require an active Portal API key / capacity allocation; all config blocks mirror `openminion setup` output for `0.1.25` and include the top-level `providers` block required by `factory.py:264-286`.

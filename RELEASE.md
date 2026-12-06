# Release Notes — NodeGuard Minion

## `v0.1.0` — 2026-12-06 (Cortensor Hackathon #5)

### Added
- **Core Triage & Remediation Pipeline (`nodeguard_minion.pipeline`)**:
  - End-to-end 5-stage incident workflow exercising `openminion==0.1.25` `APIRuntime`, `Agent`, `@tool`, `output_type`, `subagent`, `approval_callback`, `submit_turn` streaming, sessions, skills, and durable memory.
- **Zero-Key Wire-Protocol Verification Server (`nodeguard_minion.wire_server`)**:
  - Real `127.0.0.1` HTTP/1.1 `/v1/chat/completions` server with fault-injection modes (`normal`, `hallucinate_once`, `inject_429_after_tool`) so OpenMinion's real HTTP client, tool loop, grounding repair, and error paths run deterministically in CI without paid keys.
- **Operator Safety Controls**:
  - Automatic secret & host-path redaction (`redaction.py`), SSRF-safe RPC probing, strict `remediations/` path confinement, automatic `.bak` backups, and explicit operator approval gates (`allow_once` vs `deny`).
- **Local Web Console & CLI (`nodeguard_minion.web`, `nodeguard_minion.cli`)**:
  - Interactive browser UI + `nodeguard-minion` CLI commands (`demo`, `triage`, `serve`, `generate-config`, `export-memory`).
- **SDK Feedback & Executable Repros**:
  - `BUILDING_BLOCKS_TESTED.md`, `WHAT_WE_LEARNED.md`, and standalone scripts in `repros/` documenting empirical `openminion==0.1.25` behavior on Windows / Python 3.14.

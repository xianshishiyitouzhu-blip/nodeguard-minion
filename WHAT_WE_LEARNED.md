# What We Learned — Actionable Feedback for OpenMinion `0.1.25`

While building **NodeGuard Minion** on unmodified **`openminion==0.1.25`**, we wired every test and demo through OpenMinion's real HTTP client, tool-calling loop, structured-output pipeline, closure judge, and SQLite memory migrations. Below are the **4 highest-leverage findings** backed by exact source lines and zero-key standalone repros in [`repros/`](repros/README.md).

---

## Finding 1 (High Impact Bug): `_decode_json_like()` Corrupts `ClosureJudgment.final_answer` When Combining `tools` + `output_type`

- **Repro**: `PYTHONPATH=src python repros/repro_2_decode_json_like_closure_bug.py`
- **Affected Files (`openminion==0.1.25`)**:
  - `openminion/modules/llm/providers/message_payloads.py:795-809` (`_decode_json_like`)
  - `openminion/modules/llm/providers/message_payloads.py:825-837` (`_sanitize_decision_like_arguments`)
  - `openminion/modules/llm/providers/message_payloads.py:840-863` (`_normalize_submit_output_arguments`)
  - `openminion/modules/brain/schemas/closure.py:59` (`final_answer: str | None = None`)
  - `openminion/modules/brain/retry.py:463-464` (`_max_attempts_for_schema`) vs lines `332-350` (unreachable retry prompt)

### What Happens
Whenever an `Agent` has **both** `tools=[...]` and `output_type=SomePydanticModel`, the agent executes its tools and produces a valid raw JSON string (`{"incident_id": "INC-1", ...}`). Next, OpenMinion's closure gate asks the LLM to call `submit_output` matching `ClosureJudgment`, where `final_answer` is declared `type: "string"` (`str | None`).

When the LLM passes the JSON string inside `submit_output.arguments.final_answer`:
1. `_normalize_submit_output_arguments()` delegates **every** `submit_output` call (not just `Decision`!) to `_sanitize_decision_like_arguments()`.
2. Line 826 runs `_decode_json_like(value)` on **every** key **before** checking whether the payload is a `Decision` object:
   ```python
   def _sanitize_decision_like_arguments(arguments: dict[str, Any]) -> dict[str, Any]:
       args = {key: _decode_json_like(value) for key, value in arguments.items()}
       if not ("mode" in args and "reason_code" in args and "confidence" in args):
           return args
   ```
3. Because `final_answer` starts with `{`, `_decode_json_like()` recursively `json.loads()` it into a Python `dict`.
4. `ClosureJudgment.model_validate()` rejects the `dict` (`Input should be a valid string [type=string_type]`).
5. `_max_attempts_for_schema("ClosureJudgment")` in `retry.py:463-464` returns `1` (making the carefully written retry prompt at `retry.py:332-350` unreachable dead code!).
6. OpenMinion fails closed and overwrites the agent's already-valid JSON reply with:
   > `nodeguard: [act] closure judgment unavailable; turn marked unverified and stopped. Inspect the closure judge before retrying; earlier tool side effects may exist.`
7. `Agent._coerce_output()` raises `AgentOutputValidationError`.

### Observed Output (`repro_2`)
```text
[UNIT] input type(final_answer)=str -> output type(final_answer)=dict
[E2E raw_json_closure]   {"mode": "raw_json_closure", "ok": false, "wire_calls": 9, "error_type": "AgentOutputValidationError", ...}
[E2E fenced workaround]  {"mode": "normal", "ok": true, "wire_calls": 9, "incident_id": "INC-2026-1206-001", "cited_evs": ["EV-101", "EV-102", "EV-103", "EV-104"]}
```

### Suggested Upstream Fix (Minimal 3-Line Patch)
Skip recursive JSON decoding on string-typed user-facing text fields (`final_answer`, `answer`, `user_message`, `reason`), or check schema type before calling `_decode_json_like()`:
```python
_PRESERVE_STRING_KEYS = frozenset({"final_answer", "answer", "user_message", "reason", "reasoning"})

def _sanitize_decision_like_arguments(arguments: dict[str, Any]) -> dict[str, Any]:
    args = {
        key: (value if key in _PRESERVE_STRING_KEYS and isinstance(value, str) else _decode_json_like(value))
        for key, value in arguments.items()
    }
    ...
```
In addition, consider aligning `retry.py:463-464` with `retry.py:332-350` (or allowing `ClosureJudgment` to recover a stringified dict in `_normalize_structured_submit_output_payload`).

---

## Finding 2 (High Impact Ergonomics): Per-Agent `model_connections` Ignores `api_key_env` Without Duplicate Top-Level `providers`

- **Repro**: `python repros/repro_1_top_level_providers.py`
- **Affected File**: `openminion/modules/llm/providers/factory.py:264-286`

### What Happens
OpenMinion encourages defining custom OpenAI-compatible and Cortensor Portal endpoints inside `agents.<id>.model_connections.<conn>.provider_config_overrides` (including `api_key_env: "CORTENSOR_API_KEY"` or `"OPENAI_COMPATIBLE_API_KEY"`). However, `APIRuntime.from_config_path()` calls `build_runtime_llm_handle()` which reads **only** top-level `config.providers.openai`:
```text
[CASE A: model_connections only] REPRODUCED ProviderError: OpenAI provider selected but API key is missing. Set providers.openai.api_key or export OPENAI_API_KEY.
[CASE B: with top-level providers.openai] PASS (runtime booted cleanly)
```

### Suggested Upstream Fix
When resolving the runtime handle for an agent with a default `model_connections` entry, fall back to (or merge) `provider_config_overrides` (`api_key`, `api_key_env`, `base_url`, `model`) before raising `ProviderError`.

---

## Finding 3 (Decentralized Inference Performance): `9`–`10` HTTP Completions Per 3-Tool `Agent.run()` Turn

- **Observed via**: Real wire request recording (`demo/demo_transcript.json`, `repro_2`).

### What Happens
For a single `investigator.run(...)` call invoking 3 local read-only `@tool` functions (`inspect_node_logs`, `inspect_node_config`, `recall_incident_memory`), `openminion==0.1.25` emits **9 sequential `/v1/chat/completions` requests** (10 if `FreshnessContract` retries):
1. `submit_output` (`UserMessageCandidateReport` — AFE memory extraction)
2. Main completion -> calls `inspect_node_logs`
3. `submit_output` (`FreshnessContract` — web-freshness classifier, even when only local diagnostic tools are registered!)
4. Main completion -> calls `inspect_node_config`
5. Main completion -> calls `recall_incident_memory`
6. Main completion -> emits `IncidentTriageReport` JSON
7. Duplicate main completion -> emits `IncidentTriageReport` JSON a second time
8. `submit_output` (`FinalizationStatus`)
9. `submit_output` (`ClosureJudgment`)

Across a full 3-agent pipeline (`investigator` + `reviewer` subagent + `publisher`), this totals **20 HTTP round-trips** (`23` with a grounding repair turn). On hosted frontier APIs this adds latency; on **decentralized Cortensor miner networks** (e.g., `oss-20b` with 5–20 s/request and capacity contention), 20 sequential calls can stretch one incident triage past 2–4 minutes — and small/quantized miners that emit plain text instead of obeying forced `tool_choice: {"type":"function","function":{"name":"submit_output"}}` fail closed at step 9 (`repro_2` `ignore_submit_output`).

### Suggested Upstream Improvement
Expose a lightweight **`Agent(..., execution_profile="fast_local")` / `skip_freshness_classifier=True` / `skip_afe_extraction=True`** option in `run_profile_overrides` for deterministic, closed-world tool pipelines where web browsing is disabled and the host application owns domain memory and verification. Also allow `ClosureJudgment` to gracefully extract a plain JSON object when forced `submit_output` tool-calling is unsupported by a miner endpoint (matching `api/agent.py:265`).

---

## Finding 4 (Minor CLI Ergonomics): Global `--config` Flag Ordering

- **Repro**: `python repros/repro_4_home_root_isolation_and_cli_flags.py`
- **Observed**:
  - `openminion setup --config <path> --list-providers` -> **`exit 2`** (`unrecognized arguments: --config ...`)
  - `openminion --config <path> setup --list-providers` -> **`exit 0`** (`127` stdout lines)
- **Suggested Fix**: Share global flags (`--config`, `--home-root`, `--data-root`, `--no-interactive`) as a parent `argparse.ArgumentParser(add_help=False)` on subcommands so both orderings work as developers expect.

---

## What Worked Particularly Well in `openminion==0.1.25`

- **Strict `home_root` / `data_root` isolation (`repro_4`)**: Created 12 clean state files inside the caller-provided temp roots and made **`0` writes** to `~/.openminion`.
- **Automatic transient HTTP `429` recovery (`repro_3`)**: Injected a `429 rate_limit_exceeded` immediately after `inspect_node_logs` ran; OpenMinion retried once (`21` calls vs `20` baseline) and completed the full workflow cleanly with zero corrupt artifacts.
- **Scoped `@tool` registration + `approval_callback`**: `Agent.__enter__/__exit__` registers temporary custom tools cleanly without polluting other agents sharing the same `APIRuntime`, and `approval_callback` cleanly gates `WRITE_SAFE` / `dangerous=True` calls on both `allow_once` and `deny`.
- **SQLite memory migrations**: All 10 built-in migrations (`v1_baseline`–`v10_capture_bundle_receipts`) ran automatically and deterministically with zero external services.
- **Streamed turn handles (`APIRuntime.submit_turn()`)**: `RuntimeTurnHandle.stream()` yielded typed `TurnChunk` events cleanly (`12` chunks per turn) with clear `kind` discrimination.
- **`subagent()` ergonomics**: Spawning a tool-less structured-output reviewer sharing the parent's runtime took ~10 lines of code and required zero boilerplate.

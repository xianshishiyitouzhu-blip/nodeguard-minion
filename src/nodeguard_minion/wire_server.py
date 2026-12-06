"""Real HTTP/1.1 OpenAI-compatible local wire server for zero-key E2E OpenMinion testing.

OpenMinion connects to this server over real TCP/HTTP using its production HTTP client,
tool-calling parser, structured-output validator, session store, and retry/error pipeline.
Supports deterministic fault injection (`hallucinate_once`, `inject_429_after_tool`) for
verifying grounding repair and provider-error handling without external API keys.
"""

from __future__ import annotations

import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlparse

from .redaction import redact_text


class WireServerState:
    """Thread-safe request recorder and deterministic response planner."""

    def __init__(self, mode: str = "normal") -> None:
        self.mode = mode
        self.lock = threading.Lock()
        self.requests: list[dict[str, Any]] = []
        self._hallucinated_once = False
        self._injected_429 = False
        self._last_final_answer = ""
        self._last_mutation_claimed = False
        self._last_service = "cortensor-router"
        self._last_incident_id = "INC-2026-1206-001"
        self._last_tool_text = ""

    def reset(self, mode: str | None = None) -> None:
        with self.lock:
            if mode is not None:
                self.mode = mode
            self.requests.clear()
            self._hallucinated_once = False
            self._injected_429 = False
            self._last_final_answer = ""
            self._last_mutation_claimed = False
            self._last_tool_text = ""

    def plan_chat_completion(self, payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        messages: list[dict[str, Any]] = payload.get("messages") or []
        tools: list[dict[str, Any]] = payload.get("tools") or []
        tool_names = [
            (t.get("function") or {}).get("name", "")
            for t in tools
            if isinstance(t, dict)
        ]

        tool_msgs = [m for m in messages if m.get("role") == "tool"]
        user_msgs = [m for m in messages if m.get("role") == "user"]
        sys_text = " ".join(
            str(m.get("content") or "") for m in messages if m.get("role") == "system"
        )
        all_user_text = "\n".join(str(m.get("content") or "") for m in user_msgs)
        all_tool_text = "\n".join(str(m.get("content") or "") for m in tool_msgs)
        called_names = set()
        for m in messages:
            if m.get("role") == "assistant" and isinstance(m.get("tool_calls"), list):
                for tc in m["tool_calls"]:
                    fn = (tc.get("function") or {}).get("name")
                    if fn:
                        called_names.add(fn)

        with self.lock:
            req_index = len(self.requests) + 1
            self.requests.append(
                {
                    "seq": req_index,
                    "ts": time.time(),
                    "model": payload.get("model", "local-wire-model"),
                    "message_count": len(messages),
                    "tool_count": len(tool_names),
                    "tool_results_seen": len(tool_msgs),
                    "last_role": messages[-1].get("role") if messages else "none",
                    "last_preview": redact_text(str((messages[-1].get("content") if messages else "") or ""))[:140],
                }
            )

            model_name = str(payload.get("model") or "local-wire-model")
            tool_choice = payload.get("tool_choice")
            forced_fn = (
                (tool_choice.get("function") or {}).get("name")
                if isinstance(tool_choice, dict)
                else None
            )

            # Optional fault injection: 429 on completion call after at least one tool ran
            if self.mode == "inject_429_after_tool" and len(tool_msgs) > 0 and not self._injected_429:
                self._injected_429 = True
                return 429, {
                    "error": {
                        "message": "Rate limit exceeded on upstream Cortensor provider (injected test 429)",
                        "type": "rate_limit_error",
                        "code": "rate_limit_exceeded",
                    }
                }

            # Handle OpenMinion 0.1.25 internal forced `submit_output` structured calls
            # (unless mode == "ignore_submit_output", which reproduces small-model fallback behavior)
            if (
                self.mode != "ignore_submit_output"
                and (forced_fn == "submit_output" or tool_names == ["submit_output"])
            ):
                submit_args = _plan_submit_output(
                    tools[0] if tools else {},
                    last_answer=self._last_final_answer,
                    last_mutation_claimed=self._last_mutation_claimed,
                    fence_json_closure=(self.mode != "raw_json_closure"),
                )
                return 200, _chat_tool_call_response(model_name, req_index, "submit_output", submit_args)

            # Detect which agent role is calling based on tools and system/user instructions
            # Role A: Remediation Reviewer subagent (expects RemediationReview JSON, no tools)
            if "blast_radius" in sys_text or "approved_for_staging" in sys_text or "rollback_verified" in all_user_text:
                review_json = json.dumps(
                    {
                        "approved_for_staging": True,
                        "blast_radius": "LOW",
                        "rollback_verified": True,
                        "review_notes": (
                            "Remediation writes only to isolated remediations/ directory with "
                            "automatic .bak backup and zero live process restarts."
                        ),
                    }
                )
                self._last_final_answer = review_json
                self._last_mutation_claimed = False
                return 200, _chat_text_response(model_name, review_json, req_index)

            # Role B: Publisher agent (has write_remediation_bundle tool)
            if "write_remediation_bundle" in tool_names:
                if "write_remediation_bundle" not in called_names:
                    inc_match = re.search(r"INC-[0-9A-Za-z\-]+", all_user_text)
                    incident_id = inc_match.group(0) if inc_match else self._last_incident_id
                    svc_match = re.search(r"service=([a-z0-9\-_]+)", all_user_text)
                    service = svc_match.group(1) if svc_match else self._last_service
                    bundle_content = (
                        f"# Remediation Bundle — {incident_id}\n\n"
                        f"- **Service**: `{service}`\n"
                        f"- **Rollback Strategy**: Restore prior `.bak` file if verification fails.\n"
                        f"- **Safe Config Recommendations**:\n"
                        f"  - Raise `timeout_ms` to `15000`, cap `max_retries` to `3` with exponential backoff.\n"
                        f"  - Enable `circuit_breaker_enabled: true` and `healthcheck_interval_s: 30`.\n"
                        f"  - Pin immutable model SHA-256 and configure at least 2 fallback RPC endpoints.\n"
                    )
                    return 200, _chat_tool_call_response(
                        model_name,
                        req_index,
                        "write_remediation_bundle",
                        {
                            "incident_id": incident_id,
                            "filename": f"{incident_id.lower()}-{service}-remediation.md",
                            "content": bundle_content,
                        },
                    )
                # After tool result (either written or denied)
                low_tool = all_tool_text.lower()
                if any(tok in low_tool for tok in ("denied", "rejected", "not approved", "cancelled", "blocked", "confirmation")):
                    msg = "Operator denied remediation bundle write; zero files were modified."
                    self._last_final_answer = msg
                    self._last_mutation_claimed = False
                    return 200, _chat_text_response(model_name, msg, req_index)
                msg = f"Remediation bundle staged safely. Tool output: {all_tool_text[:240]}"
                self._last_final_answer = msg
                self._last_mutation_claimed = True
                return 200, _chat_text_response(model_name, msg, req_index)

            # Role C: Investigator agent (has inspect_node_logs / inspect_node_config / recall_incident_memory)
            svc_match = re.search(r"service[`'\"]?\s*[:= ]\s*([a-z0-9\-_]+)", all_user_text, re.I)
            service = svc_match.group(1) if svc_match else self._last_service
            inc_match = re.search(r"INC-[0-9A-Za-z\-]+", all_user_text)
            incident_id = inc_match.group(0) if inc_match else self._last_incident_id
            self._last_service = service
            self._last_incident_id = incident_id
            if all_tool_text:
                self._last_tool_text = all_tool_text

            is_repair_turn = "Grounding audit FAILED" in all_user_text
            if not is_repair_turn:
                if "inspect_node_logs" in tool_names and "inspect_node_logs" not in called_names:
                    return 200, _chat_tool_call_response(
                        model_name,
                        req_index,
                        "inspect_node_logs",
                        {"service_name": service, "max_lines": 50},
                    )
                if "inspect_node_config" in tool_names and "inspect_node_config" not in called_names:
                    return 200, _chat_tool_call_response(
                        model_name,
                        req_index,
                        "inspect_node_config",
                        {"service_name": service},
                    )
                sig_preview = _derive_signature(service, all_tool_text or self._last_tool_text)
                if "recall_incident_memory" in tool_names and "recall_incident_memory" not in called_names:
                    return 200, _chat_tool_call_response(
                        model_name,
                        req_index,
                        "recall_incident_memory",
                        {"signature": sig_preview},
                    )

            effective_tool_text = all_tool_text or self._last_tool_text
            sig = _derive_signature(service, effective_tool_text)

            # Synthesize IncidentTriageReport JSON grounded in observed EV-### IDs
            observed_evs = sorted(set(re.findall(r"EV-\d{3}", effective_tool_text)))
            if is_repair_turn:
                allowed_match = re.search(r"Allowed EV IDs[^\[]*(\[[^\]]+\])", all_user_text)
                if allowed_match:
                    observed_evs = sorted(set(re.findall(r"EV-\d{3}", allowed_match.group(1))))
            if not observed_evs:
                observed_evs = sorted(set(re.findall(r"EV-\d{3}", all_user_text)))
            if not observed_evs:
                observed_evs = ["EV-102"]

            cited_evs = list(observed_evs)
            if self.mode == "hallucinate_once" and not is_repair_turn:
                self._hallucinated_once = True
                # Keep emitting EV-999 across duplicate internal completion calls within Turn 1
                # until NodeGuard's grounding verifier sends an explicit repair turn.
                cited_evs = [observed_evs[0], "EV-999"]

            unescaped_tool = effective_tool_text.replace('\\"', '"').lower()
            memory_hit = '"found": true' in unescaped_tool or '"occurrences":' in unescaped_tool
            drifts = _extract_drifts(unescaped_tool)
            root_cause, severity, actions = _summarize_incident(service, effective_tool_text, cited_evs)

            report_json = json.dumps(
                {
                    "incident_id": incident_id,
                    "service": service,
                    "severity": severity,
                    "incident_signature": sig,
                    "root_cause": root_cause,
                    "cited_evidence_ids": cited_evs,
                    "config_drifts": drifts,
                    "recommended_actions": actions,
                    "memory_match": memory_hit,
                    "confidence": 0.94 if "EV-999" not in cited_evs else 0.72,
                }
            )
            self._last_final_answer = report_json
            self._last_mutation_claimed = False
            return 200, _chat_text_response(model_name, report_json, req_index)


def _plan_submit_output(
    tool_def: dict[str, Any],
    *,
    last_answer: str,
    last_mutation_claimed: bool,
    fence_json_closure: bool = True,
) -> dict[str, Any]:
    """Build a schema-valid payload for OpenMinion 0.1.25 forced `submit_output` calls."""
    params = ((tool_def.get("function") or {}).get("parameters") or {}) if isinstance(tool_def, dict) else {}
    title = str(params.get("title") or "")
    props: dict[str, Any] = params.get("properties") or {}

    if title == "UserMessageCandidateReport" or {"agent_id", "items", "session_id"}.issubset(props):
        return {"session_id": "", "agent_id": "nodeguard", "items": []}

    if title == "FreshnessContract" or "answer_mode" in props:
        return {
            "intent": "local_incident_triage",
            "domain": "other",
            "time_sensitive": False,
            "needs_live_data": False,
            "needs_sources": False,
            "needs_exact_date": False,
            "answer_mode": "local_only",
            "reason": "Operates strictly on local Cortensor node logs and configuration files.",
            "confidence": 0.99,
        }

    if title == "FinalizationStatus" or {"status", "remaining_work"}.issubset(props):
        return {
            "status": "final_answer",
            "reasoning": "Required tool calls finished and structured response was emitted.",
            "remaining_work": "",
            "blocking_reason": "",
        }

    if title == "ClosureJudgment" or {"satisfied", "next_action"}.issubset(props):
        # Work around openminion==0.1.25 `_decode_json_like()` in
        # `modules/llm/providers/message_payloads.py:795-809`, which recursively
        # `json.loads()` any tool-call string argument starting with `{` or `[`
        # into a dict/list, breaking `ClosureJudgment.final_answer: str | None`.
        # (Raw un-fenced JSON is intentionally emitted in mode='raw_json_closure'
        # inside `repros/repro_2_decode_json_like_closure_bug.py`.)
        answer_str = last_answer or "Task completed."
        if fence_json_closure and answer_str.lstrip().startswith(("{", "[")):
            answer_str = f"```json\n{answer_str}\n```"
        return {
            "satisfied": True,
            "reason": "Task satisfied with verified local tool evidence.",
            "next_action": "close",
            "final_answer": answer_str,
            "mutation_claimed": last_mutation_claimed,
        }

    # Generic schema-driven fallback for any other internal structured-output call
    out: dict[str, Any] = {}
    for key in params.get("required") or []:
        spec = props.get(key) or {}
        if "enum" in spec and spec["enum"]:
            out[key] = spec["enum"][0]
        elif spec.get("type") == "boolean":
            out[key] = True
        elif spec.get("type") in ("integer", "number"):
            out[key] = 0
        elif spec.get("type") == "array":
            out[key] = []
        elif spec.get("type") == "object":
            out[key] = {}
        else:
            out[key] = ""
    return out


def _derive_signature(service: str, tool_text: str) -> str:
    low = tool_text.lower()
    if "429" in low or "retry_storm" in low or "502" in low:
        return f"{service}:timeout-retry-storm-429-502"
    if "poi_consensus_mismatch" in low or "vram_pressure" in low:
        return f"{service}:poi-digest-mismatch-unpinned-quant"
    if "rpc_head_stalled" in low or "fallback_rpc_count=0" in low:
        return f"{service}:head-stalled-zero-fallback"
    return f"{service}:general-degradation"


def _extract_drifts(tool_text: str) -> list[str]:
    drifts: list[str] = []
    if "timeout_ms" in tool_text and ("1500" in tool_text or "2000" in tool_text):
        drifts.append("timeout_ms too low (<5000ms)")
    if "circuit_breaker_enabled" in tool_text and "false" in tool_text.lower():
        drifts.append("circuit_breaker_enabled=false")
    if "healthcheck_interval_s" in tool_text and ": 0" in tool_text:
        drifts.append("healthcheck_interval_s=0 (disabled)")
    if "backoff_strategy" in tool_text and "none" in tool_text.lower():
        drifts.append("backoff_strategy=none")
    if "pinned_sha256" in tool_text and '""' in tool_text:
        drifts.append("pinned_sha256 is empty")
    if "deterministic_seed" in tool_text and "false" in tool_text.lower():
        drifts.append("deterministic_seed=false")
    if "fallback_rpcs" in tool_text and "[]" in tool_text:
        drifts.append("fallback_rpcs is empty (SPOF)")
    return drifts


def _summarize_incident(service: str, tool_text: str, evs: list[str]) -> tuple[str, str, list[str]]:
    ev_str = ", ".join(evs)
    low = tool_text.lower()
    if "429" in low or "502" in low:
        return (
            f"Aggressive 1500ms upstream timeout with 8 immediate retries (no backoff) triggered a 429 rate-limit storm and 502 session drops ({ev_str}).",
            "P1-CRITICAL",
            [
                "Increase upstream timeout_ms from 1500ms to 15000ms and cap max_retries to 3.",
                "Enable exponential backoff with jitter and activate circuit_breaker_enabled=true.",
                "Enable periodic healthcheck_interval_s=30 and verify redacted bearer key handling.",
            ],
        )
    if "poi_consensus_mismatch" in low:
        return (
            f"Unpinned model quantization and non-deterministic seed caused PoI quorum digest mismatch under 96% VRAM KV-cache eviction pressure ({ev_str}).",
            "P1-CRITICAL",
            [
                "Pin exact approved model artifact SHA-256 and enable deterministic_seed=true.",
                "Reduce max_batch_tokens from 16384 to 8192 to eliminate KV-cache evictions.",
            ],
        )
    return (
        f"Primary RPC endpoint stalled 47 blocks behind head with zero configured fallback RPCs, backing up settlement queue ({ev_str}).",
        "P2-HIGH",
        [
            "Configure at least two independent fallback_rpcs with automatic failover.",
            "Enable healthcheck_interval_s=15 and raise timeout_ms to 8000ms.",
        ],
    )


def _chat_text_response(model: str, content: str, seq: int) -> dict[str, Any]:
    return {
        "id": f"chatcmpl-nodeguard-{seq}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": model,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": "stop",
            }
        ],
        "usage": {"prompt_tokens": 120, "completion_tokens": 85, "total_tokens": 205},
    }


def _chat_tool_call_response(model: str, seq: int, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": f"chatcmpl-nodeguard-{seq}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": model,
        "choices": [
            {
                "index": 0,
                "message": {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": f"call_ng_{seq}",
                            "type": "function",
                            "function": {
                                "name": name,
                                "arguments": json.dumps(arguments),
                            },
                        }
                    ],
                },
                "finish_reason": "tool_calls",
            }
        ],
        "usage": {"prompt_tokens": 110, "completion_tokens": 35, "total_tokens": 145},
    }


class LocalWireProviderServer:
    """Context-managed localhost HTTP server implementing OpenAI /v1/chat/completions."""

    def __init__(self, mode: str = "normal", host: str = "127.0.0.1", port: int = 0) -> None:
        self.state = WireServerState(mode=mode)
        self.host = host
        self._port = port
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def base_url(self) -> str:
        assert self._httpd is not None, "Server not started"
        return f"http://{self.host}:{self._httpd.server_port}/v1"

    @property
    def health_url(self) -> str:
        assert self._httpd is not None, "Server not started"
        return f"http://{self.host}:{self._httpd.server_port}/health"

    def start(self) -> "LocalWireProviderServer":
        state = self.state

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

            def _send_json(self, code: int, body: dict[str, Any]) -> None:
                raw = json.dumps(body).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self) -> None:  # noqa: N802
                path = urlparse(self.path).path
                if path in ("/health", "/v1/health"):
                    self._send_json(200, {"status": "ok", "service": "nodeguard-wire-provider"})
                    return
                if path in ("/v1/models", "/models"):
                    self._send_json(
                        200,
                        {"object": "list", "data": [{"id": "cortensor-local-wire", "object": "model"}]},
                    )
                    return
                self._send_json(404, {"error": f"unknown path {path}"})

            def do_POST(self) -> None:  # noqa: N802
                path = urlparse(self.path).path
                length = int(self.headers.get("Content-Length") or "0")
                raw = self.rfile.read(length) if length > 0 else b"{}"
                try:
                    payload = json.loads(raw.decode("utf-8"))
                except Exception:
                    self._send_json(400, {"error": "invalid json"})
                    return
                if path.endswith("/chat/completions"):
                    code, resp = state.plan_chat_completion(payload)
                    self._send_json(code, resp)
                    return
                self._send_json(404, {"error": f"unsupported POST {path}"})

        self._httpd = ThreadingHTTPServer((self.host, self._port), Handler)
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None

    def __enter__(self) -> "LocalWireProviderServer":
        return self.start()

    def __exit__(self, *args: Any) -> None:
        self.stop()

"""Repro #2 (openminion==0.1.25): `_decode_json_like()` corrupts `ClosureJudgment.final_answer` when an agent combines `tools=[...]` with `output_type=BaseModel`.

Root cause in installed `openminion==0.1.25`:
  1. `openminion/modules/llm/providers/message_payloads.py:840-863` (`_normalize_submit_output_arguments`)
     passes every `submit_output` tool call to `_sanitize_decision_like_arguments()` (line 825).
  2. Line 826 runs `_decode_json_like()` (`message_payloads.py:795-809`) on EVERY argument value
     BEFORE checking whether the payload is actually a `Decision` schema.
  3. When an agent returns raw JSON (`"{...}"`) and the closure judge embeds that JSON string into
     `ClosureJudgment.final_answer` (declared `str | None` in `modules/brain/schemas/closure.py:59`),
     `_decode_json_like()` parses the JSON string into a Python `dict`.
  4. `ClosureJudgment.model_validate()` rejects the `dict` (`string_type`), and because
     `modules/brain/retry.py:463-464` hardcodes `_max_attempts_for_schema("ClosureJudgment") -> 1`
     (leaving lines 332-350's retry prompt unreachable), OpenMinion fails closed and overwrites
     the reply with `[act] closure judgment unavailable; turn marked unverified and stopped...`.
  5. Wrapping the JSON string in a markdown fence (```json ... ```) avoids `_decode_json_like()`
     because the string no longer starts with `{` or `[`.

Run:
    PYTHONPATH=src python repros/repro_2_decode_json_like_closure_bug.py
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

import openminion
from openminion import Agent, AgentOutputValidationError
from openminion.modules.llm.providers.message_payloads import _normalize_submit_output_arguments

from nodeguard_minion.domain import IncidentMemoryStore
from nodeguard_minion.fixtures import materialize_scenario_workspace
from nodeguard_minion.models import IncidentTriageReport
from nodeguard_minion.runtime import build_agents_config, open_isolated_runtime, write_agents_config
from nodeguard_minion.tools import EvidenceCollector, build_diagnostic_tools
from nodeguard_minion.wire_server import LocalWireProviderServer


def _run_case(mode: str) -> dict[str, object]:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        ws = root / "ws"
        materialize_scenario_workspace(ws, "router-429-cascade")
        mem = IncidentMemoryStore(root / "mem.db")
        col = EvidenceCollector()
        read_tools, _ = build_diagnostic_tools(workspace_dir=ws, memory_store=mem, collector=col)

        with LocalWireProviderServer(mode=mode) as server:
            cfg_path = root / "agents.json"
            write_agents_config(
                cfg_path,
                build_agents_config(provider="local-wire", base_url=server.base_url, agent_id="nodeguard"),
            )
            rt = open_isolated_runtime(config_path=cfg_path, state_root=root)
            try:
                with Agent(
                    name="investigator",
                    runtime=rt,
                    agent_id="nodeguard",
                    session_id=f"repro-{mode}",
                    instructions="Return strict IncidentTriageReport JSON.",
                    tools=read_tools,
                    output_type=IncidentTriageReport,
                ) as inv:
                    try:
                        res = inv.run(
                            "Triage INC-2026-1206-001 on service=cortensor-router.",
                            timeout_seconds=40,
                        )
                        return {
                            "mode": mode,
                            "ok": True,
                            "wire_calls": len(server.state.requests),
                            "incident_id": res.output.incident_id,
                            "cited_evs": res.output.cited_evidence_ids,
                        }
                    except AgentOutputValidationError as exc:
                        return {
                            "mode": mode,
                            "ok": False,
                            "wire_calls": len(server.state.requests),
                            "error_type": type(exc).__name__,
                            "raw_text": str(getattr(exc, "raw_text", ""))[:180],
                        }
            finally:
                rt.close()


def main() -> int:
    print(f"openminion version: {openminion.__version__}")

    # Direct unit demonstration on _normalize_submit_output_arguments
    sample_args = {
        "satisfied": True,
        "next_action": "close",
        "final_answer": '{"incident_id":"INC-1","severity":"P1-CRITICAL"}',
    }
    normalized = _normalize_submit_output_arguments("submit_output", sample_args)
    print(
        f"[UNIT] input type(final_answer)={type(sample_args['final_answer']).__name__} "
        f"-> output type(final_answer)={type(normalized['final_answer']).__name__}"
    )

    # Full HTTP wire E2E comparison
    case_raw = _run_case("raw_json_closure")
    print("[E2E raw_json_closure]  ", json.dumps(case_raw))

    case_fenced = _run_case("normal")
    print("[E2E fenced workaround] ", json.dumps(case_fenced))

    case_no_tool = _run_case("ignore_submit_output")
    print("[E2E ignore_submit_out] ", json.dumps(case_no_tool))

    summary = {
        "repro": "decode_json_like_closure_bug",
        "version": openminion.__version__,
        "mutated_str_to_dict": isinstance(normalized["final_answer"], dict),
        "raw_json_closure_failed": not bool(case_raw["ok"]),
        "fenced_workaround_passed": bool(case_fenced["ok"]),
        "plain_text_fallback_failed": not bool(case_no_tool["ok"]),
    }
    print("RESULT:", json.dumps(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

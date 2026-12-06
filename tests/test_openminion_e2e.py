"""End-to-end tests executing real OpenMinion 0.1.25 Agents over localhost HTTP wire protocol."""

from __future__ import annotations

from pathlib import Path

import openminion
import pytest
from fastapi.testclient import TestClient

from nodeguard_minion.domain import IncidentMemoryStore
from nodeguard_minion.fixtures import SYNTHETIC_CFG_KEY, SYNTHETIC_LOG_BEARER
from nodeguard_minion.pipeline import run_scenario_local_wire, run_streamed_runtime_turn
from nodeguard_minion.runtime import build_agents_config, open_isolated_runtime, write_agents_config
from nodeguard_minion.web import create_app
from nodeguard_minion.wire_server import LocalWireProviderServer


def test_openminion_version_is_0_1_x() -> None:
    assert openminion.__version__.startswith("0.1.")


def test_e2e_normal_triage_allow_once_redaction_and_backup(tmp_path: Path) -> None:
    state = tmp_path / "state"
    ws = tmp_path / "workspace"

    audit1 = run_scenario_local_wire(
        scenario="router-429-cascade",
        state_dir=state,
        workspace_dir=ws,
        approval="allow_once",
        wire_mode="normal",
        request_id="e2e-normal-1",
    )
    assert audit1.status == "completed", audit1.error_message
    assert audit1.grounding is not None and audit1.grounding.passed is True
    assert audit1.repaired_after_grounding is False
    assert audit1.triage is not None
    assert audit1.triage.severity == "P1-CRITICAL"
    assert audit1.triage.incident_signature == "cortensor-router:timeout-retry-storm-429-502"
    assert set(["EV-102", "EV-103", "EV-104"]).issubset(set(audit1.triage.cited_evidence_ids))
    assert audit1.review is not None and audit1.review.approved_for_staging is True
    assert audit1.review.rollback_verified is True
    assert audit1.approval_decision == "allow_once"
    assert audit1.remediation_artifact_path is not None
    assert audit1.wire_requests_count >= 4

    artifact = ws / audit1.remediation_artifact_path
    assert artifact.exists()
    content = artifact.read_text(encoding="utf-8")
    assert SYNTHETIC_LOG_BEARER not in content
    assert SYNTHETIC_LOG_BEARER not in audit1.model_dump_json()
    assert SYNTHETIC_CFG_KEY not in audit1.model_dump_json()

    # Second run on same workspace verifies cross-session memory recall AND .bak backup creation
    audit2 = run_scenario_local_wire(
        scenario="router-429-cascade",
        state_dir=state,
        workspace_dir=ws,
        approval="allow_once",
        wire_mode="normal",
        request_id="e2e-normal-2",
    )
    assert audit2.status == "completed", audit2.error_message
    assert audit2.memory_recalled is True
    assert artifact.with_suffix(".md.bak").exists()

    snap = IncidentMemoryStore(state / "memory.db").export_snapshot()
    assert snap["count"] == 1
    assert snap["memories"][0]["occurrences"] == 2


def test_e2e_hallucination_triggers_same_session_repair(tmp_path: Path) -> None:
    state = tmp_path / "state"
    audit = run_scenario_local_wire(
        scenario="router-429-cascade",
        state_dir=state,
        approval="allow_once",
        wire_mode="hallucinate_once",
        request_id="e2e-repair-1",
    )
    assert audit.status == "completed", audit.error_message
    assert audit.repaired_after_grounding is True
    assert audit.grounding is not None and audit.grounding.passed is True
    assert audit.triage is not None
    assert "EV-999" not in audit.triage.cited_evidence_ids
    assert set(["EV-102", "EV-103", "EV-104"]).issubset(set(audit.triage.cited_evidence_ids))


def test_e2e_approval_deny_blocks_all_disk_writes(tmp_path: Path) -> None:
    state = tmp_path / "state"
    ws = tmp_path / "workspace"
    audit = run_scenario_local_wire(
        scenario="miner-poi-mismatch",
        state_dir=state,
        workspace_dir=ws,
        approval="deny",
        wire_mode="normal",
        request_id="e2e-deny-1",
    )
    assert audit.status == "denied_write", audit.error_message
    assert audit.approval_decision == "deny"
    assert audit.remediation_artifact_path is None
    assert list((ws / "remediations").glob("*")) == []


def test_e2e_idempotent_duplicate_request_returns_cached_result(tmp_path: Path) -> None:
    state = tmp_path / "state"
    a1 = run_scenario_local_wire(
        scenario="rpc-stall-no-fallback",
        state_dir=state,
        approval="allow_once",
        wire_mode="normal",
        request_id="e2e-idem-42",
    )
    assert a1.status == "completed", a1.error_message

    a2 = run_scenario_local_wire(
        scenario="rpc-stall-no-fallback",
        state_dir=state,
        approval="allow_once",
        wire_mode="normal",
        request_id="e2e-idem-42",
    )
    assert a2.session_id == a1.session_id
    assert a2.result_id == a1.result_id
    assert a2.triage == a1.triage


def test_e2e_streamed_submit_turn_handle(tmp_path: Path) -> None:
    state = tmp_path / "state"
    with LocalWireProviderServer(mode="normal") as server:
        cfg_path = state / "agents.json"
        write_agents_config(
            cfg_path,
            build_agents_config(provider="local-wire", base_url=server.base_url, agent_id="nodeguard"),
        )
        rt = open_isolated_runtime(config_path=cfg_path, state_root=state)
        try:
            res = run_streamed_runtime_turn(
                runtime=rt,
                agent_id="nodeguard",
                prompt="Verify rollback_verified and blast_radius for INC-2026-1206-003.",
            )
        finally:
            rt.close()
    assert res["chunk_count"] >= 1
    assert "final_text" in res["chunk_kinds"] or bool(res["final_text"])


def test_fastapi_dashboard_routes(tmp_path: Path) -> None:
    state = tmp_path / "web_state"

    def _cb(*, scenario: str, approval: str, wire_mode: str, request_id: str | None):
        return run_scenario_local_wire(
            scenario=scenario,
            state_dir=state,
            approval=approval,
            wire_mode=wire_mode,
            request_id=request_id,
        )

    app = create_app(state_dir=state, run_callback=_cb)
    client = TestClient(app)

    assert client.get("/").status_code == 200
    assert client.get("/api/health").json()["status"] == "ok"
    assert len(client.get("/api/scenarios").json()["scenarios"]) == 3

    post_res = client.post(
        "/api/triage",
        json={"scenario": "rpc-stall-no-fallback", "approval": "deny", "wire_mode": "normal"},
    )
    assert post_res.status_code == 200
    body = post_res.json()["audit"]
    assert body["status"] == "denied_write"
    assert body["approval_decision"] == "deny"
    assert len(client.get("/api/runs").json()["runs"]) == 1


def test_e2e_transient_429_after_tool_recovers_cleanly(tmp_path: Path) -> None:
    state = tmp_path / "state"
    ws = tmp_path / "workspace"
    audit = run_scenario_local_wire(
        scenario="router-429-cascade",
        state_dir=state,
        workspace_dir=ws,
        approval="allow_once",
        wire_mode="inject_429_after_tool",
        request_id="e2e-429-retry-1",
    )
    assert audit.status == "completed", audit.error_message
    assert audit.grounding is not None and audit.grounding.passed is True
    assert audit.wire_requests_count >= 21
    assert audit.remediation_artifact_path is not None
    assert (ws / audit.remediation_artifact_path).exists()

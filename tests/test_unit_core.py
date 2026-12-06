"""Deterministic unit tests for redaction, grounding, SQLite ledger, memory, configs, and skills."""

from __future__ import annotations

from pathlib import Path

import pytest

from nodeguard_minion.domain import IncidentMemoryStore, RequestLedger
from nodeguard_minion.fixtures import SCENARIOS, materialize_scenario_workspace
from nodeguard_minion.grounding import build_repair_prompt, verify_triage_grounding
from nodeguard_minion.models import IncidentTriageReport
from nodeguard_minion.redaction import contains_unredacted_secret, redact_text
from nodeguard_minion.runtime import SUPPORTED_PROVIDERS, build_agents_config, load_skill_playbooks
from nodeguard_minion.tools import _is_safe_probe_url, _safe_filename


def test_redaction_scrubs_secrets_and_home_paths() -> None:
    fake_api_key = "sk" + "-fixture-redaction-unit-999999"
    fake_gh = "ghp" + "_" + "a" * 32
    fake_win_path = "C:" + "\\Users\\alice\\secret.txt"
    sample = (
        f"Authorization: Bearer {fake_api_key} "
        f"{fake_gh} "
        "key=0x" + "ab" * 32 + " "
        f"path={fake_win_path} /home/bob/config.json"
    )
    assert contains_unredacted_secret(sample) is True
    cleaned = redact_text(sample)
    assert fake_api_key not in cleaned
    assert fake_gh not in cleaned
    assert "abababab" not in cleaned
    assert "alice" not in cleaned
    assert "bob" not in cleaned
    assert "<USER_HOME>" in cleaned


def test_request_ledger_idempotency_and_conflict(tmp_path: Path) -> None:
    ledger = RequestLedger(tmp_path / "req.db")
    r1 = ledger.create_or_get("req-001", "Triage router incident")
    assert r1.status == "pending"

    ledger.complete("req-001", result_id="res-1", run_id="run-1", output_json='{"ok": true}')
    r2 = ledger.create_or_get("req-001", "Triage router incident")
    assert r2.status == "completed"
    assert r2.session_id == r1.session_id
    assert r2.output_json == '{"ok": true}'

    with pytest.raises(ValueError, match="different prompt"):
        ledger.create_or_get("req-001", "Different prompt for same id")


def test_incident_memory_store_occurrences_and_snapshot(tmp_path: Path) -> None:
    store = IncidentMemoryStore(tmp_path / "mem.db")
    assert store.recall("sig:missing") is None

    m1 = store.remember(
        signature="cortensor-router:429",
        service="cortensor-router",
        severity="P1-CRITICAL",
        root_cause="Timeout retry storm",
        recommended_actions=["Raise timeout_ms"],
        evidence_ids=["EV-102", "EV-103"],
        remediation_path="remediations/fix.md",
    )
    assert m1["occurrences"] == 1

    m2 = store.remember(
        signature="cortensor-router:429",
        service="cortensor-router",
        severity="P1-CRITICAL",
        root_cause="Timeout retry storm (verified)",
        recommended_actions=["Raise timeout_ms", "Enable breaker"],
        evidence_ids=["EV-102", "EV-103", "EV-104"],
    )
    assert m2["occurrences"] == 2
    assert m2["remediation_path"] == "remediations/fix.md"

    snap = store.export_snapshot()
    assert snap["schema_version"] == "nodeguard-memory-v1"
    assert snap["count"] == 1


def test_grounding_detects_hallucinated_and_missing_evidence() -> None:
    bad_report = IncidentTriageReport(
        incident_id="INC-1",
        service="cortensor-router",
        severity="P1-CRITICAL",
        incident_signature="cortensor-router:429",
        root_cause="Retry storm caused 429 burst on router.",
        cited_evidence_ids=["EV-101", "EV-999"],
        recommended_actions=["Increase timeout"],
        confidence=0.8,
    )
    res = verify_triage_grounding(
        bad_report,
        observed_evidence_ids=["EV-101", "EV-102", "EV-103"],
        critical_evidence_ids=["EV-102", "EV-103"],
    )
    assert res.passed is False
    assert res.hallucinated_evidence_ids == ["EV-999"]
    assert res.missing_critical_evidence_ids == ["EV-102", "EV-103"]
    repair_prompt = build_repair_prompt(res)
    assert "EV-999" in repair_prompt
    assert "EV-102" in repair_prompt

    good_report = bad_report.model_copy(update={"cited_evidence_ids": ["EV-101", "EV-102", "EV-103"]})
    ok = verify_triage_grounding(
        good_report,
        observed_evidence_ids=["EV-101", "EV-102", "EV-103"],
        critical_evidence_ids=["EV-102", "EV-103"],
    )
    assert ok.passed is True
    assert ok.hallucinated_evidence_ids == []


def test_provider_configs_and_skills_load() -> None:
    for provider in SUPPORTED_PROVIDERS:
        cfg = build_agents_config(
            provider=provider,
            base_url="http://127.0.0.1:9999/v1" if provider == "local-wire" else None,
        )
        assert cfg["default_agent"] == "nodeguard"
        assert "nodeguard" in cfg["agents"]
        assert cfg["action_policy"]["default_action"] == "require_confirm"

    skills_dir = Path(__file__).resolve().parents[1] / "skills"
    playbooks = load_skill_playbooks(skills_dir)
    assert "cortensor-router-triage" in playbooks
    assert "rpc-latency-diagnostics" in playbooks
    assert "EV-###" in playbooks["cortensor-router-triage"]


def test_tool_safety_guards_and_scenario_materialization(tmp_path: Path) -> None:
    assert _safe_filename("inc-001.md") == "inc-001.md"
    with pytest.raises(ValueError):
        _safe_filename("../escape.md")
    with pytest.raises(ValueError):
        _safe_filename("nested/file.md")

    assert _is_safe_probe_url("http://127.0.0.1:8080/health") is True
    assert _is_safe_probe_url("https://api.cortensor.app/v1") is True
    assert _is_safe_probe_url("http://169.254.169.254/latest/meta-data/") is False
    assert _is_safe_probe_url("http://10.0.0.1/admin") is False
    assert _is_safe_probe_url("file:///etc/passwd") is False

    for name in SCENARIOS:
        ws = materialize_scenario_workspace(tmp_path / name, name)
        svc = str(SCENARIOS[name]["service"])
        assert (ws / "logs" / f"{svc}.jsonl").exists()
        assert (ws / "config" / f"{svc}.json").exists()

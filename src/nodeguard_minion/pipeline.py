"""Five-stage OpenMinion 0.1.25 incident triage, grounding repair, review, and remediation pipeline."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from uuid import uuid4

from openminion import (
    Agent,
    AgentOutputValidationError,
    APIRuntime,
    ProviderError,
    TurnTimeoutError,
    subagent,
)
from openminion.api import TurnChunk, TurnResponse

from .domain import IncidentMemoryStore, RequestLedger
from .fixtures import SCENARIOS, materialize_scenario_workspace
from .grounding import build_repair_prompt, verify_triage_grounding
from .models import IncidentTriageReport, RemediationReview, RunAuditRecord
from .redaction import redact_text
from .runtime import (
    build_agents_config,
    load_skill_playbooks,
    open_isolated_runtime,
    write_agents_config,
)
from .tools import EvidenceCollector, build_diagnostic_tools
from .wire_server import LocalWireProviderServer

DEFAULT_SKILLS_DIR = Path(__file__).resolve().parents[2] / "skills"


def make_operator_approval_callback(
    *,
    allowed_tool: str,
    decision: str,
    events: list[dict[str, Any]],
):
    """Create a strict single-use operator approval callback for OpenMinion write gates."""
    allow = decision == "allow_once"
    consumed = False

    def decide(tool_name: str, args: dict[str, Any], approval_id: str) -> bool:
        nonlocal consumed
        if tool_name != allowed_tool:
            events.append({"approval_id": approval_id, "tool": tool_name, "granted": False, "reason": "unexpected_tool"})
            return False
        if not allow:
            events.append({"approval_id": approval_id, "tool": tool_name, "granted": False, "reason": "operator_denied"})
            return False
        if consumed:
            events.append({"approval_id": approval_id, "tool": tool_name, "granted": False, "reason": "allowance_already_consumed"})
            return False
        consumed = True
        events.append(
            {
                "approval_id": approval_id,
                "tool": tool_name,
                "granted": True,
                "filename": str(args.get("filename", "")),
            }
        )
        return True

    return decide


class NodeGuardPipeline:
    """Coordinates an idempotent, grounded, approval-gated OpenMinion incident workflow."""

    def __init__(
        self,
        *,
        runtime: APIRuntime,
        workspace_dir: str | Path,
        state_dir: str | Path,
        agent_id: str = "nodeguard",
        provider_mode: str = "local-wire",
        skills_dir: str | Path | None = None,
        wire_server: LocalWireProviderServer | None = None,
    ) -> None:
        self.runtime = runtime
        self.workspace_dir = Path(workspace_dir).resolve()
        self.state_dir = Path(state_dir).resolve()
        self.agent_id = agent_id
        self.provider_mode = provider_mode
        self.skills_dir = Path(skills_dir) if skills_dir else DEFAULT_SKILLS_DIR
        self.wire_server = wire_server
        self.ledger = RequestLedger(self.state_dir / "requests.db")
        self.memory = IncidentMemoryStore(self.state_dir / "memory.db")
        self.skills = load_skill_playbooks(self.skills_dir)

    def execute_incident(
        self,
        *,
        incident_id: str,
        service: str,
        title: str,
        request_id: str | None = None,
        approval: str = "allow_once",
        critical_evidence_ids: list[str] | None = None,
        timeout_seconds: float = 60.0,
    ) -> RunAuditRecord:
        """Run all 5 stages end-to-end through real OpenMinion 0.1.25 Agents."""
        if approval not in ("allow_once", "deny"):
            raise ValueError("approval must be 'allow_once' or 'deny'")

        req_id = request_id or f"req-{incident_id.lower()}-{uuid4().hex[:8]}"
        prompt = (
            f"Triage incident {incident_id} on service={service}: {title}. "
            "Call inspect_node_logs, inspect_node_config, and recall_incident_memory first, "
            "then return a strict IncidentTriageReport JSON citing ONLY observed EV-### IDs."
        )

        # Stage 1: Application-owned idempotency ledger
        record = self.ledger.create_or_get(req_id, prompt)
        if record.status == "completed" and record.output_json:
            return RunAuditRecord.model_validate_json(record.output_json)
        if record.status == "failed":
            raise ValueError(f"Request '{req_id}' previously failed and will not be silently replayed.")

        collector = EvidenceCollector()
        read_tools, write_tool = build_diagnostic_tools(
            workspace_dir=self.workspace_dir,
            memory_store=self.memory,
            collector=collector,
        )

        skill_context = self.skills.get("cortensor-router-triage", "")
        investigator_instructions = (
            "You are NodeGuard Minion, a local-first Cortensor incident triage agent. "
            "Follow the loaded SKILL playbook strictly. Never fabricate evidence IDs. "
            "Return exact JSON matching IncidentTriageReport.\n\n"
            f"{skill_context[:800]}"
        )

        wire_start = len(self.wire_server.state.requests) if self.wire_server else 0
        approval_events: list[dict[str, Any]] = []
        repaired = False

        try:
            # Stage 2: Investigator Agent (read-only @tools + Pydantic output_type + session_id)
            with Agent(
                name="investigator",
                runtime=self.runtime,
                agent_id=self.agent_id,
                session_id=record.session_id,
                instructions=investigator_instructions,
                tools=read_tools,
                output_type=IncidentTriageReport,
            ) as investigator:
                inv_result = investigator.run(prompt, timeout_seconds=timeout_seconds)
                report: IncidentTriageReport = inv_result.output

                # Stage 3: Deterministic grounding check + same-session repair turn if needed
                grounding = verify_triage_grounding(
                    report,
                    observed_evidence_ids=collector.observed_evidence_ids,
                    critical_evidence_ids=critical_evidence_ids,
                )
                if not grounding.passed:
                    repaired = True
                    repair_result = investigator.run(
                        build_repair_prompt(grounding),
                        session_id=record.session_id,
                        timeout_seconds=timeout_seconds,
                    )
                    report = repair_result.output
                    inv_result = repair_result
                    grounding = verify_triage_grounding(
                        report,
                        observed_evidence_ids=collector.observed_evidence_ids,
                        critical_evidence_ids=critical_evidence_ids,
                    )
                    if not grounding.passed:
                        raise RuntimeError(f"Grounding repair still failed: {grounding.notes}")

                # Stage 4: Bounded subagent delegation for blast-radius & rollback review
                reviewer = subagent(
                    investigator,
                    name="remediation-reviewer",
                    instructions=(
                        "Review the proposed remediation actions for blast_radius (LOW/MEDIUM/HIGH), "
                        "rollback_verified (bool), and approved_for_staging (bool). "
                        "Return exact JSON matching RemediationReview."
                    ),
                    output_type=RemediationReview,
                    timeout_seconds=int(timeout_seconds),
                )
                review_prompt = (
                    f"Review remediation for {report.incident_id} ({report.service}, {report.severity}). "
                    f"Actions: {json.dumps(report.recommended_actions)}. "
                    "Verify rollback_verified and blast_radius."
                )
                review: RemediationReview = reviewer.run(review_prompt, timeout_seconds=timeout_seconds).output

            # Stage 5: Approval-gated write via Publisher Agent
            approval_cb = make_operator_approval_callback(
                allowed_tool="write_remediation_bundle",
                decision=approval,
                events=approval_events,
            )
            pub_session = f"{record.session_id}-pub"
            with Agent(
                name="publisher",
                runtime=self.runtime,
                agent_id=self.agent_id,
                session_id=pub_session,
                instructions=(
                    "You stage verified remediation bundles by calling write_remediation_bundle. "
                    "If the operator denies confirmation, report the denial cleanly without retrying."
                ),
                tools=[write_tool],
            ) as publisher:
                pub_prompt = (
                    f"Stage remediation bundle for {report.incident_id} service={report.service}. "
                    f"Signature: {report.incident_signature}. "
                    f"Actions: {'; '.join(report.recommended_actions)}."
                )
                publisher.run(
                    pub_prompt,
                    timeout_seconds=timeout_seconds,
                    approval_callback=approval_cb,
                )

            wire_end = len(self.wire_server.state.requests) if self.wire_server else 0
            written_path = collector.written_artifacts[-1] if collector.written_artifacts else None

            if approval_events:
                actual_decision = "allow_once" if approval_events[0]["granted"] else "deny"
            elif written_path:
                actual_decision = "allow_once"
            else:
                actual_decision = "deny" if approval == "deny" else "not_requested"

            # Commit durable cross-session memory when remediation was staged (or verified triage completed)
            if written_path:
                self.memory.remember(
                    signature=report.incident_signature,
                    service=report.service,
                    severity=report.severity,
                    root_cause=report.root_cause,
                    recommended_actions=report.recommended_actions,
                    evidence_ids=report.cited_evidence_ids,
                    remediation_path=written_path,
                )
                final_status = "completed"
            elif approval == "deny":
                final_status = "denied_write"
            else:
                final_status = "completed"

            audit = RunAuditRecord(
                request_id=req_id,
                incident_id=incident_id,
                service=service,
                session_id=record.session_id,
                provider_mode=self.provider_mode,
                status=final_status,
                repaired_after_grounding=repaired,
                grounding=grounding,
                triage=report,
                review=review,
                approval_decision=actual_decision,
                remediation_artifact_path=written_path,
                result_id=str(getattr(inv_result, "id", "") or ""),
                run_id=str(getattr(inv_result, "run_id", "") or ""),
                wire_requests_count=max(0, wire_end - wire_start),
                memory_recalled=collector.memory_recalled,
            )
            self.ledger.complete(
                req_id,
                result_id=audit.result_id,
                run_id=audit.run_id,
                output_json=audit.model_dump_json(),
            )
            return audit

        except (ProviderError, TurnTimeoutError, AgentOutputValidationError, Exception) as exc:
            err_msg = redact_text(f"{type(exc).__name__}: {exc}")
            wire_end = len(self.wire_server.state.requests) if self.wire_server else 0
            failed_audit = RunAuditRecord(
                request_id=req_id,
                incident_id=incident_id,
                service=service,
                session_id=record.session_id,
                provider_mode=self.provider_mode,
                status="failed",
                repaired_after_grounding=repaired,
                wire_requests_count=max(0, wire_end - wire_start),
                memory_recalled=collector.memory_recalled,
                error_message=err_msg,
            )
            self.ledger.fail(req_id, output_json=failed_audit.model_dump_json())
            return failed_audit


def run_streamed_runtime_turn(
    *,
    runtime: APIRuntime,
    agent_id: str,
    prompt: str,
    session_id: str = "ng-stream-session",
    approval: str = "deny",
    timeout_s: float = 45.0,
) -> dict[str, Any]:
    """Exercise APIRuntime.submit_turn() + RuntimeTurnHandle.stream() + resolve_approval()."""
    payload: dict[str, object] = {
        "message": prompt,
        "agent_id": agent_id,
        "session_id": session_id,
        "timeout_seconds": timeout_s,
        "deliver": False,
    }
    handle = runtime.submit_turn(payload=payload)
    seen_chunks: list[dict[str, Any]] = []
    approvals_resolved = 0
    for chunk in handle.stream():
        assert isinstance(chunk, TurnChunk)
        seen_chunks.append({"kind": chunk.kind, "sequence": chunk.sequence})
        if chunk.kind == "approval" and chunk.data.get("phase") == "requested":
            handle.resolve_approval(
                approval_id=str(chunk.data["approval_id"]),
                decision=approval,
            )
            approvals_resolved += 1
    response: TurnResponse = handle.result(timeout_s=timeout_s)
    return {
        "session_id": session_id,
        "chunk_count": len(seen_chunks),
        "chunk_kinds": sorted({c["kind"] for c in seen_chunks}),
        "approvals_resolved": approvals_resolved,
        "final_text": redact_text(str(response.final_text or "")),
    }


def run_scenario_local_wire(
    *,
    scenario: str = "router-429-cascade",
    state_dir: str | Path,
    workspace_dir: str | Path | None = None,
    approval: str = "allow_once",
    wire_mode: str = "normal",
    request_id: str | None = None,
) -> RunAuditRecord:
    """Convenience runner spinning up the real localhost HTTP wire provider for one scenario."""
    if scenario not in SCENARIOS:
        raise ValueError(f"Unknown scenario '{scenario}'. Choices: {sorted(SCENARIOS)}")
    sc = SCENARIOS[scenario]
    state_root = Path(state_dir).resolve()
    ws_root = Path(workspace_dir).resolve() if workspace_dir else (state_root / "workspace")
    materialize_scenario_workspace(ws_root, scenario)

    with LocalWireProviderServer(mode=wire_mode) as server:
        cfg_path = state_root / "agents.local-wire.json"
        cfg = build_agents_config(
            provider="local-wire",
            base_url=server.base_url,
            model="cortensor-local-wire",
            agent_id="nodeguard",
        )
        write_agents_config(cfg_path, cfg)
        runtime = open_isolated_runtime(config_path=cfg_path, state_root=state_root)
        try:
            pipe = NodeGuardPipeline(
                runtime=runtime,
                workspace_dir=ws_root,
                state_dir=state_root,
                agent_id="nodeguard",
                provider_mode=f"local-wire:{wire_mode}",
                wire_server=server,
            )
            return pipe.execute_incident(
                incident_id=str(sc["incident_id"]),
                service=str(sc["service"]),
                title=str(sc["title"]),
                request_id=request_id,
                approval=approval,
                critical_evidence_ids=list(sc["critical_evidence_ids"]),  # type: ignore[arg-type]
            )
        finally:
            runtime.close()

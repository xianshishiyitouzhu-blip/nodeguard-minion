"""Typed Pydantic schemas for NodeGuard Minion structured OpenMinion outputs."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class IncidentTriageReport(BaseModel):
    """Structured triage report returned by the OpenMinion investigator Agent."""

    incident_id: str = Field(..., min_length=1, description="Unique incident identifier")
    service: str = Field(..., min_length=1, description="Affected Cortensor or RPC service")
    severity: Literal["P1-CRITICAL", "P2-HIGH", "P3-MEDIUM", "P4-LOW"]
    incident_signature: str = Field(
        ...,
        min_length=3,
        description="Canonical fingerprint used for cross-session memory recall",
    )
    root_cause: str = Field(..., min_length=10, description="Evidence-backed root cause summary")
    cited_evidence_ids: list[str] = Field(
        ...,
        min_length=1,
        description="Exact EV-### evidence IDs observed via read-only diagnostic tools",
    )
    config_drifts: list[str] = Field(
        default_factory=list,
        description="Observed configuration parameters deviating from safe defaults",
    )
    recommended_actions: list[str] = Field(
        ...,
        min_length=1,
        description="Ordered, minimal, rollback-safe remediation steps",
    )
    memory_match: bool = Field(
        default=False,
        description="Whether durable cross-session memory matched a prior verified incident",
    )
    confidence: float = Field(..., ge=0.0, le=1.0)


class RemediationReview(BaseModel):
    """Bounded subagent review assessing blast radius and rollback safety before writes."""

    approved_for_staging: bool
    blast_radius: Literal["LOW", "MEDIUM", "HIGH"]
    rollback_verified: bool
    review_notes: str = Field(..., min_length=5)


class GroundingResult(BaseModel):
    """Deterministic audit comparing cited evidence against actual tool outputs."""

    passed: bool
    observed_evidence_ids: list[str]
    cited_evidence_ids: list[str]
    hallucinated_evidence_ids: list[str] = Field(default_factory=list)
    missing_critical_evidence_ids: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class RunAuditRecord(BaseModel):
    """Full inspectable telemetry and decision ledger for one NodeGuard Minion run."""

    request_id: str
    incident_id: str
    service: str
    session_id: str
    provider_mode: str
    status: Literal["completed", "denied_write", "failed"]
    repaired_after_grounding: bool = False
    grounding: GroundingResult | None = None
    triage: IncidentTriageReport | None = None
    review: RemediationReview | None = None
    approval_decision: Literal["allow_once", "deny", "not_requested"] = "not_requested"
    remediation_artifact_path: str | None = None
    result_id: str = ""
    run_id: str = ""
    wire_requests_count: int = 0
    memory_recalled: bool = False
    error_message: str = ""

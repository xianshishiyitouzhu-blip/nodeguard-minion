"""Deterministic grounding verification catching fabricated evidence IDs or claims."""

from __future__ import annotations

from .models import GroundingResult, IncidentTriageReport


def verify_triage_grounding(
    report: IncidentTriageReport,
    *,
    observed_evidence_ids: list[str],
    critical_evidence_ids: list[str] | None = None,
) -> GroundingResult:
    """Verify every cited EV-### ID was actually observed by read-only tools in this run."""
    observed_set = set(observed_evidence_ids)
    cited = list(dict.fromkeys(report.cited_evidence_ids))
    hallucinated = [eid for eid in cited if eid not in observed_set]
    required = list(critical_evidence_ids or [])
    missing_critical = [eid for eid in required if eid not in set(cited)]

    notes: list[str] = []
    if not observed_set:
        notes.append("No tool-observed evidence IDs were recorded before report synthesis.")
    if hallucinated:
        notes.append(f"Fabricated or unobserved evidence IDs cited: {', '.join(hallucinated)}")
    if missing_critical:
        notes.append(f"Critical observed evidence IDs omitted: {', '.join(missing_critical)}")

    passed = bool(observed_set) and not hallucinated and not missing_critical
    if passed:
        notes.append("All cited evidence IDs verified against observed tool outputs.")

    return GroundingResult(
        passed=passed,
        observed_evidence_ids=sorted(observed_set),
        cited_evidence_ids=cited,
        hallucinated_evidence_ids=hallucinated,
        missing_critical_evidence_ids=missing_critical,
        notes=notes,
    )


def build_repair_prompt(grounding: GroundingResult) -> str:
    """Construct a same-session repair instruction forcing exact observed evidence IDs."""
    return (
        "Grounding audit FAILED on your previous IncidentTriageReport. "
        f"Invalid/unobserved evidence IDs: {grounding.hallucinated_evidence_ids}. "
        f"Missing critical evidence IDs: {grounding.missing_critical_evidence_ids}. "
        f"Allowed observed evidence IDs from tool calls are strictly: {grounding.observed_evidence_ids}. "
        "Re-emit a corrected IncidentTriageReport JSON using ONLY the allowed observed evidence IDs "
        "and covering every missing critical evidence ID."
    )

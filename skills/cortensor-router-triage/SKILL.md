# Purpose

Triage Cortensor Router (`/api/v2/completions`) and Portal (`/v1`) degradation incidents
using strictly observed log, configuration, and health-probe evidence, then stage an
approval-gated remediation bundle without ever mutating host files before operator consent.

# Metadata

1. `skill_id`: `cortensor-router-triage`
2. `capability_pack`: `nodeguard-diagnostics`
3. `capability_domain`: `cortensor_operations`
4. `requires_tools`: `inspect_node_logs`, `inspect_node_config`, `recall_incident_memory`, `write_remediation_bundle`
5. `forbidden_claims`: unverified root causes, fabricated evidence IDs, or silent writes without approval
6. `evidence_expectations`: every root-cause claim must cite concrete `EV-###` evidence IDs returned by read-only tools

# Procedure

1. Call `inspect_node_logs` for the affected Cortensor service (`cortensor-router` or `cortensord-miner`) and record all `EV-###` evidence IDs.
2. Call `inspect_node_config` to inspect redacted runtime parameters (`timeout_ms`, `max_retries`, `upstream_rpc`, `healthcheck_interval_s`) and flag misconfiguration drift.
3. Call `recall_incident_memory` with the derived `incident_signature` to check whether an identical incident was previously resolved.
4. Synthesize a strictly structured `IncidentTriageReport` citing ONLY observed `EV-###` IDs.
5. Hand off the proposed patch to the bounded remediation reviewer before calling approval-gated `write_remediation_bundle`.
6. Explicitly record denied approvals or failed probes rather than masking them.

# Stop Conditions

1. Stop when every claim in `IncidentTriageReport` is grounded in observed `EV-###` evidence and the operator approval decision (`allow_once` or `deny`) is recorded.
2. Stop immediately if logs or config files are unreadable and report the exact missing evidence.

# Purpose

Diagnose JSON-RPC latency spikes, HTTP 429 rate-limit bursts, and upstream timeout cascades
affecting Cortensor validator/miner RPC dependencies.

# Metadata

1. `skill_id`: `rpc-latency-diagnostics`
2. `capability_pack`: `nodeguard-diagnostics`
3. `capability_domain`: `rpc_observability`
4. `requires_tools`: `probe_rpc_endpoint`, `inspect_node_logs`, `inspect_node_config`
5. `forbidden_claims`: claiming live RPC recovery without an observed HTTP 200 probe
6. `evidence_expectations`: include exact HTTP status code, latency in milliseconds, and `EV-###` log IDs

# Procedure

1. Probe the target local or public RPC endpoint using `probe_rpc_endpoint` (strictly read-only).
2. Cross-reference probe status/latency against recent `EV-###` entries from `inspect_node_logs`.
3. Inspect timeout and retry settings in `inspect_node_config` to identify retry storms or undersized timeouts.
4. Recommend concrete bounded changes (exponential backoff, circuit-breaker threshold, fallback RPC pool) without auto-applying them.

# Stop Conditions

1. Stop when root cause is backed by both log evidence and config/probe readings, or when network restrictions prevent live probing (report explicitly).

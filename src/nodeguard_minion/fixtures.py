"""Realistic Cortensor Mainnet Alpha incident workspaces for demos and deterministic tests."""

from __future__ import annotations

import json
from pathlib import Path

# Synthetic dummy values assembled at runtime solely to exercise redaction rules
SYNTHETIC_LOG_BEARER = "sk" + "-fixture-redaction-log-999999"
SYNTHETIC_CFG_KEY = "sk" + "-fixture-redaction-cfg-123456"

SCENARIOS: dict[str, dict[str, object]] = {
    "router-429-cascade": {
        "incident_id": "INC-2026-1206-001",
        "service": "cortensor-router",
        "title": "Cortensor Router /api/v2/completions 429 & 502 upstream timeout cascade",
        "logs": [
            {"id": "EV-101", "ts": "2026-12-06T11:40:01Z", "level": "INFO", "msg": "cortensor-router booted model=gpt-oss-20b endpoint=/api/v2/completions"},
            {"id": "EV-102", "ts": "2026-12-06T11:41:12Z", "level": "WARN", "msg": "upstream_timeout duration_ms=1504 limit_ms=1500 miner=node-alpha-07 retry=1/8"},
            {"id": "EV-103", "ts": "2026-12-06T11:41:13Z", "level": "ERROR", "msg": f"http_429_rate_limited upstream=portal-eu-1 retry_storm_qps=42 authorization=Bearer {SYNTHETIC_LOG_BEARER}"},
            {"id": "EV-104", "ts": "2026-12-06T11:41:15Z", "level": "ERROR", "msg": "http_502_bad_gateway session_drop=19 circuit_breaker=disabled"},
        ],
        "config": {
            "service": "cortensor-router",
            "listen_addr": "127.0.0.1:5010",
            "api_endpoint": "/api/v2/completions",
            "timeout_ms": 1500,
            "max_retries": 8,
            "backoff_strategy": "none",
            "circuit_breaker_enabled": False,
            "api_key": SYNTHETIC_CFG_KEY,
            "healthcheck_interval_s": 0,
        },
        "expected_signature": "cortensor-router:timeout-retry-storm-429-502",
        "critical_evidence_ids": ["EV-102", "EV-103", "EV-104"],
    },
    "miner-poi-mismatch": {
        "incident_id": "INC-2026-1206-002",
        "service": "cortensord-miner",
        "title": "Cortensor Miner PoI digest mismatch & stale quantization drift",
        "logs": [
            {"id": "EV-201", "ts": "2026-12-06T11:50:00Z", "level": "INFO", "msg": "cortensord-miner joined epoch=412 session=0x88ab"},
            {"id": "EV-202", "ts": "2026-12-06T11:50:44Z", "level": "ERROR", "msg": "poi_consensus_mismatch local_digest=0xaa12 expected_quorum_digest=0xbb91 model_tag=gemma4-q4_0"},
            {"id": "EV-203", "ts": "2026-12-06T11:50:49Z", "level": "WARN", "msg": "vram_pressure used_mb=23650 total_mb=24576 kv_cache_evictions=14"},
        ],
        "config": {
            "service": "cortensord-miner",
            "model_tag": "gemma4-q4_0",
            "pinned_sha256": "",
            "deterministic_seed": False,
            "max_batch_tokens": 16384,
            "healthcheck_interval_s": 60,
        },
        "expected_signature": "cortensord-miner:poi-digest-mismatch-unpinned-quant",
        "critical_evidence_ids": ["EV-202", "EV-203"],
    },
    "rpc-stall-no-fallback": {
        "incident_id": "INC-2026-1206-003",
        "service": "rpc-gateway",
        "title": "Arbitrum/Cortensor settlement RPC stall with single-endpoint SPOF",
        "logs": [
            {"id": "EV-301", "ts": "2026-12-06T11:55:02Z", "level": "ERROR", "msg": "rpc_head_stalled lag_blocks=47 endpoint=https://primary-rpc.invalid"},
            {"id": "EV-302", "ts": "2026-12-06T11:55:19Z", "level": "ERROR", "msg": "failover_unavailable fallback_rpc_count=0 tx_queue_depth=31"},
        ],
        "config": {
            "service": "rpc-gateway",
            "primary_rpc": "https://primary-rpc.invalid",
            "fallback_rpcs": [],
            "timeout_ms": 2000,
            "healthcheck_interval_s": 0,
        },
        "expected_signature": "rpc-gateway:head-stalled-zero-fallback",
        "critical_evidence_ids": ["EV-301", "EV-302"],
    },
}


def materialize_scenario_workspace(root_dir: str | Path, scenario_name: str = "router-429-cascade") -> Path:
    """Create a realistic local operations workspace with logs and configs for a scenario."""
    if scenario_name not in SCENARIOS:
        raise ValueError(f"Unknown scenario '{scenario_name}'. Available: {sorted(SCENARIOS)}")
    sc = SCENARIOS[scenario_name]
    workspace = Path(root_dir)
    logs_dir = workspace / "logs"
    cfg_dir = workspace / "config"
    rem_dir = workspace / "remediations"
    for d in (logs_dir, cfg_dir, rem_dir):
        d.mkdir(parents=True, exist_ok=True)

    service = str(sc["service"])
    log_file = logs_dir / f"{service}.jsonl"
    log_lines = [json.dumps(entry) for entry in sc["logs"]]  # type: ignore[union-attr]
    log_file.write_text("\n".join(log_lines) + "\n", encoding="utf-8")

    cfg_file = cfg_dir / f"{service}.json"
    cfg_file.write_text(json.dumps(sc["config"], indent=2) + "\n", encoding="utf-8")
    return workspace

"""OpenMinion @tool definitions enforcing strict Read-Only vs. Approval-Gated Write separation."""

from __future__ import annotations

import ipaddress
import json
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from .domain import IncidentMemoryStore
from .redaction import contains_unredacted_secret, redact_text


@dataclass
class EvidenceCollector:
    """Captures concrete tool-observed evidence IDs and side-effect audit trails per run."""

    observed_evidence_ids: list[str] = field(default_factory=list)
    tool_invocations: list[dict[str, Any]] = field(default_factory=list)
    written_artifacts: list[str] = field(default_factory=list)
    memory_recalled: bool = False

    def record_evidence(self, eid: str) -> None:
        if eid not in self.observed_evidence_ids:
            self.observed_evidence_ids.append(eid)

    def record_call(self, tool_name: str, summary: str) -> None:
        self.tool_invocations.append(
            {"tool": tool_name, "ts": round(time.time(), 3), "summary": redact_text(summary)}
        )


def _safe_service_name(name: str) -> str:
    cleaned = "".join(ch for ch in name.strip() if ch.isalnum() or ch in ("-", "_"))
    if not cleaned:
        raise ValueError("Invalid service name")
    return cleaned


def _safe_filename(name: str) -> str:
    cleaned = Path(name).name
    if not cleaned or cleaned in (".", "..") or "/" in name or "\\" in name:
        raise ValueError(f"Unsafe filename rejected: {name!r}")
    return cleaned


def _is_safe_probe_url(url: str) -> bool:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        return False
    host = (parsed.hostname or "").lower()
    if not host:
        return False
    if host in ("localhost", "127.0.0.1", "::1"):
        return True
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_link_local or ip.is_multicast:
            return False
    except ValueError:
        pass
    return True


def build_diagnostic_tools(
    *,
    workspace_dir: str | Path,
    memory_store: IncidentMemoryStore,
    collector: EvidenceCollector,
) -> tuple[list[Any], Any]:
    """Build real OpenMinion @tool functions bound to workspace_dir and memory_store.

    Returns (read_only_tools, write_remediation_tool).
    """
    from openminion import tool

    root = Path(workspace_dir).resolve()

    @tool(min_scope="READ_ONLY", idempotent=True)
    def inspect_node_logs(service_name: str, max_lines: int = 50) -> str:
        """Inspect recent structured logs for a Cortensor/RPC service with automatic secret redaction."""
        svc = _safe_service_name(service_name)
        log_path = root / "logs" / f"{svc}.jsonl"
        if not log_path.exists():
            collector.record_call("inspect_node_logs", f"missing log file for {svc}")
            return json.dumps({"service": svc, "error": "log_file_not_found", "entries": []})

        raw_lines = log_path.read_text(encoding="utf-8").splitlines()[-max(1, min(max_lines, 200)) :]
        entries: list[dict[str, Any]] = []
        for idx, line in enumerate(raw_lines, start=1):
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                obj = {"id": f"EV-{idx:03d}", "level": "RAW", "msg": line}
            eid = str(obj.get("id") or f"EV-{idx:03d}")
            collector.record_evidence(eid)
            entries.append(
                {
                    "id": eid,
                    "ts": str(obj.get("ts", "")),
                    "level": str(obj.get("level", "INFO")),
                    "msg": redact_text(str(obj.get("msg", ""))),
                }
            )
        collector.record_call("inspect_node_logs", f"read {len(entries)} entries for {svc}")
        return json.dumps({"service": svc, "entry_count": len(entries), "entries": entries})

    @tool(min_scope="READ_ONLY", idempotent=True)
    def inspect_node_config(service_name: str) -> str:
        """Inspect a Cortensor/RPC service configuration JSON with secrets redacted and drift flags."""
        svc = _safe_service_name(service_name)
        cfg_path = root / "config" / f"{svc}.json"
        if not cfg_path.exists():
            collector.record_call("inspect_node_config", f"missing config for {svc}")
            return json.dumps({"service": svc, "error": "config_not_found"})

        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        redacted_cfg: dict[str, Any] = {}
        for k, v in cfg.items():
            if any(tok in k.lower() for tok in ("key", "secret", "token", "password")):
                redacted_cfg[k] = "[REDACTED]"
            else:
                redacted_cfg[k] = redact_text(v) if isinstance(v, str) else v

        drifts: list[str] = []
        if isinstance(cfg.get("timeout_ms"), int) and cfg["timeout_ms"] < 5000:
            drifts.append(f"timeout_ms={cfg['timeout_ms']} (<5000ms)")
        if cfg.get("circuit_breaker_enabled") is False:
            drifts.append("circuit_breaker_enabled=false")
        if cfg.get("healthcheck_interval_s") == 0:
            drifts.append("healthcheck_interval_s=0")
        if cfg.get("backoff_strategy") == "none":
            drifts.append("backoff_strategy=none")
        if "pinned_sha256" in cfg and not str(cfg.get("pinned_sha256") or "").strip():
            drifts.append("pinned_sha256 is empty")
        if cfg.get("deterministic_seed") is False:
            drifts.append("deterministic_seed=false")
        if "fallback_rpcs" in cfg and not cfg.get("fallback_rpcs"):
            drifts.append("fallback_rpcs is empty")

        collector.record_call("inspect_node_config", f"audited {svc} config ({len(drifts)} drifts)")
        return json.dumps({"service": svc, "config": redacted_cfg, "drifts": drifts})

    @tool(min_scope="READ_ONLY", idempotent=True)
    def probe_rpc_endpoint(url: str) -> str:
        """Perform a safe read-only HTTP health probe against a localhost or public HTTPS endpoint."""
        if not _is_safe_probe_url(url):
            collector.record_call("probe_rpc_endpoint", f"blocked unsafe url {url}")
            return json.dumps({"url": url, "ok": False, "error": "blocked_non_public_or_invalid_url"})
        t0 = time.perf_counter()
        try:
            resp = httpx.get(url, timeout=5.0, follow_redirects=False)
            latency_ms = round((time.perf_counter() - t0) * 1000, 1)
            collector.record_call("probe_rpc_endpoint", f"HTTP {resp.status_code} ({latency_ms}ms)")
            return json.dumps(
                {
                    "url": url,
                    "ok": 200 <= resp.status_code < 300,
                    "http_status": resp.status_code,
                    "latency_ms": latency_ms,
                }
            )
        except Exception as exc:
            latency_ms = round((time.perf_counter() - t0) * 1000, 1)
            collector.record_call("probe_rpc_endpoint", f"probe failed ({latency_ms}ms)")
            return json.dumps({"url": url, "ok": False, "latency_ms": latency_ms, "error": str(exc)[:180]})

    @tool(min_scope="READ_ONLY", idempotent=True)
    def recall_incident_memory(signature: str) -> str:
        """Look up prior verified root causes and remediation runs matching an incident signature."""
        hit = memory_store.recall(signature.strip())
        if hit:
            collector.memory_recalled = True
            collector.record_call("recall_incident_memory", f"HIT for {signature} (occurrences={hit['occurrences']})")
            return json.dumps({"found": True, "memory": hit})
        collector.record_call("recall_incident_memory", f"MISS for {signature}")
        return json.dumps({"found": False, "signature": signature})

    @tool(min_scope="WRITE_SAFE", idempotent=False, dangerous=True)
    def write_remediation_bundle(incident_id: str, filename: str, content: str) -> str:
        """Write an approval-gated remediation runbook/patch inside remediations/ with backup & secret guard."""
        safe_name = _safe_filename(filename)
        if contains_unredacted_secret(content):
            raise ValueError("Refusing to write remediation bundle containing unredacted secrets or host paths")
        rem_dir = root / "remediations"
        rem_dir.mkdir(parents=True, exist_ok=True)
        target = (rem_dir / safe_name).resolve()
        if rem_dir.resolve() not in target.parents:
            raise ValueError("Path traversal outside remediations/ rejected")

        backup_path = ""
        if target.exists():
            bak = target.with_suffix(target.suffix + ".bak")
            shutil.copy2(target, bak)
            backup_path = bak.name

        target.write_text(redact_text(content), encoding="utf-8")
        rel_out = f"remediations/{safe_name}"
        collector.written_artifacts.append(rel_out)
        collector.record_call("write_remediation_bundle", f"wrote {rel_out} for {incident_id}")
        return json.dumps(
            {
                "written": True,
                "incident_id": incident_id,
                "relative_path": rel_out,
                "backup_created": backup_path,
                "bytes": target.stat().st_size,
            }
        )

    read_tools = [
        inspect_node_logs,
        inspect_node_config,
        probe_rpc_endpoint,
        recall_incident_memory,
    ]
    return read_tools, write_remediation_bundle

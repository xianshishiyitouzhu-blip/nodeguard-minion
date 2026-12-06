"""Local FastAPI web dashboard for NodeGuard Minion interactive triage and telemetry inspection."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from .domain import IncidentMemoryStore, RequestLedger
from .fixtures import SCENARIOS


class TriageRequestBody(BaseModel):
    scenario: str = "router-429-cascade"
    approval: str = "allow_once"
    wire_mode: str = "normal"
    request_id: str | None = None


def create_app(
    *,
    state_dir: str | Path,
    run_callback: Any,
) -> FastAPI:
    """Build the local NodeGuard Minion FastAPI application."""
    state_root = Path(state_dir).resolve()
    state_root.mkdir(parents=True, exist_ok=True)
    ledger = RequestLedger(state_root / "requests.db")
    memory = IncidentMemoryStore(state_root / "memory.db")

    app = FastAPI(
        title="NodeGuard Minion Console",
        version="0.1.0",
        description="Local-first Cortensor incident triage & OpenMinion 0.1.25 execution console.",
    )

    @app.get("/", response_class=HTMLResponse)
    def index() -> str:
        return _DASHBOARD_HTML

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "service": "nodeguard-minion", "version": "0.1.0"}

    @app.get("/api/scenarios")
    def list_scenarios() -> dict[str, Any]:
        items = [
            {
                "key": k,
                "incident_id": v["incident_id"],
                "service": v["service"],
                "title": v["title"],
                "expected_signature": v["expected_signature"],
            }
            for k, v in SCENARIOS.items()
        ]
        return {"scenarios": items}

    @app.get("/api/runs")
    def list_runs() -> dict[str, Any]:
        records = ledger.list_recent(limit=20)
        parsed = []
        for r in records:
            payload = None
            if r.output_json:
                try:
                    payload = json.loads(r.output_json)
                except json.JSONDecodeError:
                    payload = None
            parsed.append(
                {
                    "request_id": r.request_id,
                    "session_id": r.session_id,
                    "status": r.status,
                    "result_id": r.result_id,
                    "run_id": r.run_id,
                    "audit": payload,
                }
            )
        return {"runs": parsed}

    @app.get("/api/memory")
    def get_memory() -> dict[str, Any]:
        return memory.export_snapshot()

    @app.post("/api/triage")
    def run_triage(body: TriageRequestBody) -> dict[str, Any]:
        if body.scenario not in SCENARIOS:
            raise HTTPException(status_code=400, detail=f"Unknown scenario: {body.scenario}")
        if body.approval not in ("allow_once", "deny"):
            raise HTTPException(status_code=400, detail="approval must be 'allow_once' or 'deny'")
        if body.wire_mode not in ("normal", "hallucinate_once", "inject_429_after_tool"):
            raise HTTPException(status_code=400, detail="Invalid wire_mode")
        audit = run_callback(
            scenario=body.scenario,
            approval=body.approval,
            wire_mode=body.wire_mode,
            request_id=body.request_id,
        )
        return {"audit": audit.model_dump()}

    return app


_DASHBOARD_HTML = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width,initial-scale=1" />
  <title>NodeGuard Minion — OpenMinion 0.1.25 Console</title>
  <style>
    :root { --bg:#0b1020; --panel:#131a2e; --border:#253052; --text:#e6edf7; --muted:#8fa3c7; --accent:#4cc9f0; --ok:#2ec4b6; --warn:#ffb703; --err:#ef476f; }
    * { box-sizing: border-box; }
    body { margin: 0; font-family: ui-sans-serif, system-ui, -apple-system, Segoe UI, Roboto, sans-serif; background: var(--bg); color: var(--text); }
    header { padding: 18px 28px; border-bottom: 1px solid var(--border); display: flex; justify-content: space-between; align-items: center; }
    h1 { margin: 0; font-size: 1.25rem; letter-spacing: 0.02em; }
    .badge { font-size: 0.75rem; padding: 4px 10px; border-radius: 999px; background: #1c2848; color: var(--accent); border: 1px solid var(--border); }
    main { max-width: 1180px; margin: 22px auto; padding: 0 20px; display: grid; grid-template-columns: 360px 1fr; gap: 18px; }
    .card { background: var(--panel); border: 1px solid var(--border); border-radius: 12px; padding: 18px; }
    label { display: block; font-size: 0.82rem; color: var(--muted); margin: 12px 0 6px; }
    select, input, button { width: 100%; padding: 10px 12px; border-radius: 8px; border: 1px solid var(--border); background: #0d1426; color: var(--text); font-size: 0.9rem; }
    button { margin-top: 16px; background: linear-gradient(135deg, #2563eb, #0ea5e9); border: none; font-weight: 600; cursor: pointer; }
    button:disabled { opacity: 0.55; cursor: wait; }
    .pill { display: inline-block; padding: 3px 9px; border-radius: 999px; font-size: 0.76rem; font-weight: 600; margin-right: 6px; }
    .pill.ok { background: rgba(46,196,182,.16); color: var(--ok); }
    .pill.warn { background: rgba(255,183,3,.16); color: var(--warn); }
    .pill.err { background: rgba(239,71,111,.16); color: var(--err); }
    pre { background: #070b16; border: 1px solid var(--border); border-radius: 8px; padding: 12px; overflow-x: auto; font-size: 0.8rem; color: #cfe2ff; }
    .muted { color: var(--muted); font-size: 0.85rem; }
    .grid2 { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin-top: 12px; }
    @media (max-width: 860px) { main { grid-template-columns: 1fr; } }
  </style>
</head>
<body>
  <header>
    <div>
      <h1>NodeGuard Minion — Cortensor Incident Triage &amp; Remediation</h1>
      <div class="muted">Real OpenMinion 0.1.25 SDK &bull; Grounded EV-### Audit &bull; Subagent Review &bull; Approval-Gated Writes</div>
    </div>
    <span class="badge">Cortensor Hackathon #5 &bull; MIT</span>
  </header>
  <main>
    <section class="card">
      <h2 style="margin-top:0;font-size:1rem;">Run Incident Workflow</h2>
      <label for="scenario">Incident Scenario</label>
      <select id="scenario">
        <option value="router-429-cascade">Cortensor Router 429/502 Timeout Cascade</option>
        <option value="miner-poi-mismatch">Cortensor Miner PoI Digest Mismatch</option>
        <option value="rpc-stall-no-fallback">RPC Gateway Head Stall (Zero Fallback)</option>
      </select>
      <label for="approval">Operator Approval Gate (write_remediation_bundle)</label>
      <select id="approval">
        <option value="allow_once">allow_once (stage backup-safe runbook)</option>
        <option value="deny">deny (block disk write &amp; verify 0 mutations)</option>
      </select>
      <label for="wire_mode">Wire Provider Mode (Zero-Key Local HTTP)</label>
      <select id="wire_mode">
        <option value="normal">normal (grounded tool loop)</option>
        <option value="hallucinate_once">hallucinate_once (inject EV-999 &rarr; trigger same-session repair)</option>
        <option value="inject_429_after_tool">inject_429_after_tool (test OpenMinion HTTP 429 error path)</option>
      </select>
      <button id="runBtn">Execute OpenMinion Triage Run</button>
      <div id="statusMsg" class="muted" style="margin-top:10px;"></div>
      <hr style="border:0;border-top:1px solid var(--border);margin:18px 0;" />
      <h3 style="margin:0 0 8px;font-size:.92rem;">Durable Cross-Session Memory</h3>
      <pre id="memOut">Loading memory...</pre>
    </section>
    <section class="card">
      <h2 style="margin-top:0;font-size:1rem;">Latest Inspectable Execution Audit</h2>
      <div id="badges" style="margin-bottom:10px;"></div>
      <pre id="auditOut">Click "Execute OpenMinion Triage Run" to run a live wire-level OpenMinion 0.1.25 session.</pre>
    </section>
  </main>
  <script>
    async function refreshMemory() {
      const r = await fetch('/api/memory');
      const j = await r.json();
      document.getElementById('memOut').textContent = JSON.stringify(j, null, 2);
    }
    document.getElementById('runBtn').addEventListener('click', async () => {
      const btn = document.getElementById('runBtn');
      const status = document.getElementById('statusMsg');
      btn.disabled = true;
      status.textContent = 'Running real OpenMinion 0.1.25 APIRuntime turn...';
      try {
        const res = await fetch('/api/triage', {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({
            scenario: document.getElementById('scenario').value,
            approval: document.getElementById('approval').value,
            wire_mode: document.getElementById('wire_mode').value
          })
        });
        const data = await res.json();
        const a = data.audit || data;
        const badges = [];
        badges.push(`<span class="pill ${a.status === 'completed' ? 'ok' : a.status === 'denied_write' ? 'warn' : 'err'}">status: ${a.status}</span>`);
        if (a.grounding) badges.push(`<span class="pill ${a.grounding.passed ? 'ok' : 'err'}">grounding: ${a.grounding.passed ? 'VERIFIED' : 'FAILED'}</span>`);
        if (a.repaired_after_grounding) badges.push(`<span class="pill warn">same-session repair triggered</span>`);
        if (a.memory_recalled) badges.push(`<span class="pill ok">memory recall HIT</span>`);
        badges.push(`<span class="pill">approval: ${a.approval_decision}</span>`);
        document.getElementById('badges').innerHTML = badges.join('');
        document.getElementById('auditOut').textContent = JSON.stringify(a, null, 2);
        status.textContent = `Completed request ${a.request_id} (wire calls: ${a.wire_requests_count}).`;
        await refreshMemory();
      } catch (e) {
        status.textContent = 'Error: ' + e;
      } finally {
        btn.disabled = false;
      }
    });
    refreshMemory();
  </script>
</body>
</html>
"""

"""Repro #3 (openminion==0.1.25): Behavior when provider returns HTTP 429 after a tool executes.

Injects a single HTTP `429 rate_limit_exceeded` on `/v1/chat/completions` right after the first
read-only `@tool` call (`inspect_node_logs`) returns to the runtime, and records:
  - total HTTP calls made (showing whether OpenMinion retries or aborts)
  - final pipeline status (`completed` vs `failed`)
  - exact surfaced error message (if failed)
  - whether any partial remediation file was accidentally written on disk

Run:
    PYTHONPATH=src python repros/repro_3_429_after_tool.py
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

import openminion

from nodeguard_minion.pipeline import run_scenario_local_wire


def main() -> int:
    print(f"openminion version: {openminion.__version__}")
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        state = root / "state"
        ws = root / "workspace"
        audit = run_scenario_local_wire(
            scenario="router-429-cascade",
            state_dir=state,
            workspace_dir=ws,
            approval="allow_once",
            wire_mode="inject_429_after_tool",
            request_id="repro-429-post-tool",
        )
        rem_files = [p.name for p in (ws / "remediations").glob("*")]
        summary = {
            "repro": "http_429_after_tool",
            "version": openminion.__version__,
            "status": audit.status,
            "wire_requests_count": audit.wire_requests_count,
            "remediation_files_written": rem_files,
            "error_message": audit.error_message[:220],
        }
        print("RESULT:", json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

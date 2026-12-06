"""Command-line interface for NodeGuard Minion (OpenMinion 0.1.25)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import uvicorn

from .domain import IncidentMemoryStore
from .fixtures import SCENARIOS
from .pipeline import (
    NodeGuardPipeline,
    run_scenario_local_wire,
    run_streamed_runtime_turn,
)
from .runtime import (
    SUPPORTED_PROVIDERS,
    build_agents_config,
    open_isolated_runtime,
    write_agents_config,
)
from .web import create_app
from .wire_server import LocalWireProviderServer


def cmd_triage(args: argparse.Namespace) -> int:
    state_dir = Path(args.state_dir)
    if args.config:
        sc = SCENARIOS[args.scenario]
        from .fixtures import materialize_scenario_workspace

        ws = Path(args.workspace or (state_dir / "workspace"))
        materialize_scenario_workspace(ws, args.scenario)
        runtime = open_isolated_runtime(config_path=args.config, state_root=state_dir)
        try:
            pipe = NodeGuardPipeline(
                runtime=runtime,
                workspace_dir=ws,
                state_dir=state_dir,
                agent_id=args.agent,
                provider_mode=f"configured:{args.agent}",
            )
            audit = pipe.execute_incident(
                incident_id=str(sc["incident_id"]),
                service=str(sc["service"]),
                title=str(sc["title"]),
                request_id=args.request_id,
                approval=args.approval,
                critical_evidence_ids=list(sc["critical_evidence_ids"]),  # type: ignore[arg-type]
            )
        finally:
            runtime.close()
    else:
        audit = run_scenario_local_wire(
            scenario=args.scenario,
            state_dir=state_dir,
            workspace_dir=args.workspace,
            approval=args.approval,
            wire_mode=args.wire_mode,
            request_id=args.request_id,
        )

    out_text = audit.model_dump_json(indent=2)
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(out_text + "\n", encoding="utf-8")
    print(out_text)
    return 0 if audit.status in ("completed", "denied_write") else 1


def cmd_demo(args: argparse.Namespace) -> int:
    """Run the 4-phase showcase: allow_once, grounding repair, deny gate, and memory recall."""
    state_dir = Path(args.state_dir)
    print("=== NodeGuard Minion Demo (OpenMinion 0.1.25 Real Wire Runs) ===")

    print("\n[1/4] Grounding Hallucination Injection -> Same-Session Repair + Approval ALLOW...")
    r1 = run_scenario_local_wire(
        scenario="router-429-cascade",
        state_dir=state_dir,
        approval="allow_once",
        wire_mode="hallucinate_once",
        request_id="demo-phase1-repair-allow",
    )
    print(f"  status={r1.status} repaired={r1.repaired_after_grounding} artifact={r1.remediation_artifact_path} wire_calls={r1.wire_requests_count}")

    print("\n[2/4] Cross-Session Durable Memory Recall on Repeat Incident...")
    r2 = run_scenario_local_wire(
        scenario="router-429-cascade",
        state_dir=state_dir,
        approval="allow_once",
        wire_mode="normal",
        request_id="demo-phase2-memory-hit",
    )
    print(f"  status={r2.status} memory_recalled={r2.memory_recalled} signature={r2.triage.incident_signature if r2.triage else None}")

    print("\n[3/4] Operator Approval DENY Gate on Miner PoI Mismatch (0 disk writes)...")
    r3 = run_scenario_local_wire(
        scenario="miner-poi-mismatch",
        state_dir=state_dir,
        approval="deny",
        wire_mode="normal",
        request_id="demo-phase3-deny-gate",
    )
    print(f"  status={r3.status} approval={r3.approval_decision} artifact={r3.remediation_artifact_path}")

    print("\n[4/4] Streamed APIRuntime.submit_turn() + RuntimeTurnHandle.stream()...")
    with LocalWireProviderServer(mode="normal") as server:
        cfg_path = state_dir / "agents.stream-demo.json"
        write_agents_config(
            cfg_path,
            build_agents_config(provider="local-wire", base_url=server.base_url, agent_id="nodeguard"),
        )
        rt = open_isolated_runtime(config_path=cfg_path, state_root=state_dir)
        try:
            stream_info = run_streamed_runtime_turn(
                runtime=rt,
                agent_id="nodeguard",
                prompt="Review blast_radius and rollback_verified for INC-2026-1206-003.",
            )
        finally:
            rt.close()
    print(f"  chunks={stream_info['chunk_count']} kinds={stream_info['chunk_kinds']}")

    summary = {
        "phase1_repair_allow": r1.model_dump(),
        "phase2_memory_recall": r2.model_dump(),
        "phase3_deny_gate": r3.model_dump(),
        "phase4_streamed_turn": stream_info,
    }
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
        print(f"\nSaved full JSON transcript to {out_path}")
    ok = (
        r1.status == "completed"
        and r1.repaired_after_grounding
        and r2.status == "completed"
        and r2.memory_recalled
        and r3.status == "denied_write"
        and r3.remediation_artifact_path is None
        and stream_info["chunk_count"] >= 1
    )
    return 0 if ok else 1


def cmd_generate_config(args: argparse.Namespace) -> int:
    cfg = build_agents_config(
        provider=args.provider,
        base_url=args.base_url,
        model=args.model,
        agent_id=args.agent,
    )
    if args.out:
        write_agents_config(args.out, cfg)
        print(f"Wrote OpenMinion config for provider='{args.provider}' to {args.out}")
    else:
        print(json.dumps(cfg, indent=2))
    return 0


def cmd_export_memory(args: argparse.Namespace) -> int:
    store = IncidentMemoryStore(Path(args.state_dir) / "memory.db")
    snap = store.export_snapshot()
    print(json.dumps(snap, indent=2))
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    state_dir = Path(args.state_dir)

    def _run_cb(*, scenario: str, approval: str, wire_mode: str, request_id: str | None):
        return run_scenario_local_wire(
            scenario=scenario,
            state_dir=state_dir,
            approval=approval,
            wire_mode=wire_mode,
            request_id=request_id,
        )

    app = create_app(state_dir=state_dir, run_callback=_run_cb)
    uvicorn.run(app, host=args.host, port=args.port)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="nodeguard-minion",
        description="Local-first Cortensor incident triage & remediation agent on OpenMinion 0.1.25",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_triage = sub.add_parser("triage", help="Run full 5-stage incident triage & remediation workflow")
    p_triage.add_argument("--scenario", choices=sorted(SCENARIOS), default="router-429-cascade")
    p_triage.add_argument("--approval", choices=("allow_once", "deny"), default="allow_once")
    p_triage.add_argument(
        "--wire-mode",
        choices=("normal", "hallucinate_once", "inject_429_after_tool"),
        default="normal",
    )
    p_triage.add_argument("--config", default=None, help="Explicit OpenMinion agents.json for live provider")
    p_triage.add_argument("--agent", default="nodeguard", help="Configured agent id in agents.json")
    p_triage.add_argument("--state-dir", default=".nodeguard_state")
    p_triage.add_argument("--workspace", default=None)
    p_triage.add_argument("--request-id", default=None)
    p_triage.add_argument("--out", default=None, help="Optional JSON output path")
    p_triage.set_defaults(func=cmd_triage)

    p_demo = sub.add_parser("demo", help="Run the 4-phase live OpenMinion 0.1.25 showcase")
    p_demo.add_argument("--state-dir", default=".nodeguard_state/demo")
    p_demo.add_argument("--out", default=None)
    p_demo.set_defaults(func=cmd_demo)

    p_cfg = sub.add_parser("generate-config", help="Generate provider-neutral OpenMinion agents.json")
    p_cfg.add_argument("--provider", choices=SUPPORTED_PROVIDERS, default="cortensor-portal")
    p_cfg.add_argument("--base-url", default=None)
    p_cfg.add_argument("--model", default=None)
    p_cfg.add_argument("--agent", default="nodeguard")
    p_cfg.add_argument("--out", default=None)
    p_cfg.set_defaults(func=cmd_generate_config)

    p_mem = sub.add_parser("export-memory", help="Export durable incident memory snapshot as JSON")
    p_mem.add_argument("--state-dir", default=".nodeguard_state")
    p_mem.set_defaults(func=cmd_export_memory)

    p_srv = sub.add_parser("serve", help="Start the local FastAPI interactive console")
    p_srv.add_argument("--host", default="127.0.0.1")
    p_srv.add_argument("--port", type=int, default=8742)
    p_srv.add_argument("--state-dir", default=".nodeguard_state/web")
    p_srv.set_defaults(func=cmd_serve)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

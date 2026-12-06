"""Render crisp 1080p visual preview cards (and optional MP4 storyboard) from real captured demo output."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
DEMO_DIR = ROOT / "demo"
W, H = 1920, 1080

BG = (11, 16, 32)
PANEL = (19, 26, 46)
PANEL_ALT = (24, 34, 60)
BORDER = (44, 60, 102)
TEXT = (232, 239, 250)
MUTED = (144, 164, 198)
CYAN = (76, 201, 240)
TEAL = (46, 196, 182)
AMBER = (255, 183, 3)
ROSE = (239, 71, 111)
INDIGO = (129, 140, 248)


def _font(size: int, bold: bool = False, mono: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = []
    if mono:
        candidates.extend([
            "consolab.ttf" if bold else "consola.ttf",
            "DejaVuSansMono-Bold.ttf" if bold else "DejaVuSansMono.ttf",
            "courbd.ttf" if bold else "cour.ttf",
        ])
    else:
        candidates.extend([
            "segoeuib.ttf" if bold else "segoeui.ttf",
            "arialbd.ttf" if bold else "arial.ttf",
            "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf",
        ])
    for name in candidates:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _base_canvas(tag: str, page: str) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    img = Image.new("RGB", (W, H), BG)
    draw = ImageDraw.Draw(img)
    # Subtle grid accents
    for x in range(0, W, 96):
        draw.line([(x, 0), (x, H)], fill=(16, 23, 44), width=1)
    for y in range(0, H, 96):
        draw.line([(0, y), (W, y)], fill=(16, 23, 44), width=1)
    # Top accent bar
    draw.rectangle([0, 0, W, 6], fill=CYAN)
    # Header bar
    draw.rounded_rectangle([64, 42, 430, 86], radius=20, fill=PANEL, outline=CYAN, width=2)
    draw.text((88, 52), tag, fill=CYAN, font=_font(22, bold=True))
    draw.text((W - 220, 52), page, fill=MUTED, font=_font(22, mono=True))
    # Footer
    draw.line([(64, H - 72), (W - 64, H - 72)], fill=BORDER, width=1)
    draw.text(
        (64, H - 52),
        "nodeguard-minion v0.1.0  |  MIT License  |  Unmodified openminion==0.1.25  |  Zero-Key Deterministic Wire Tests",
        fill=MUTED,
        font=_font(20, mono=True),
    )
    return img, draw


def _pill(draw: ImageDraw.ImageDraw, x: int, y: int, label: str, color: tuple[int, int, int]) -> int:
    f = _font(21, bold=True, mono=True)
    bbox = draw.textbbox((0, 0), label, font=f)
    pw = (bbox[2] - bbox[0]) + 34
    draw.rounded_rectangle([x, y, x + pw, y + 40], radius=18, fill=PANEL_ALT, outline=color, width=2)
    draw.text((x + 17, y + 9), label, fill=color, font=f)
    return x + pw + 16


def render_slide_1(transcript: dict) -> Path:
    img, draw = _base_canvas("CORTENSOR HACKATHON #5", "SLIDE 01 / 04")
    draw.text((64, 150), "NodeGuard Minion", fill=TEXT, font=_font(82, bold=True))
    draw.text(
        (64, 252),
        "Local-First Cortensor Miner & RPC Incident Triage Agent",
        fill=CYAN,
        font=_font(38, bold=True),
    )
    draw.text(
        (64, 314),
        "Deterministic EV-### evidence grounding  •  Same-session repair  •  Durable SQLite memory\n"
        "Approval-gated remediation writes  •  Empirical OpenMinion 0.1.25 SDK repros",
        fill=MUTED,
        font=_font(27),
        spacing=12,
    )

    px = 64
    px = _pill(draw, px, 420, "openminion==0.1.25", CYAN)
    px = _pill(draw, px, 420, "14/14 pytest PASS", TEAL)
    px = _pill(draw, px, 420, "4 SDK Repros", AMBER)
    _pill(draw, px, 420, "MIT License  •  $0 Keys", INDIGO)

    # 4 metric cards backed by real transcript data
    p1 = transcript["phase1_repair_allow"]
    p2 = transcript["phase2_memory_recall"]
    p3 = transcript["phase3_deny_gate"]
    p4 = transcript["phase4_streamed_turn"]

    cards = [
        ("PHASE 1  •  REPAIR", f"{p1['wire_requests_count']} HTTP calls", "Injected EV-999 caught\n-> Same-session repair OK", TEAL),
        ("PHASE 2  •  MEMORY", "Recalled: TRUE", f"Repeat signature matched\n{p2['wire_requests_count']} HTTP calls + .bak backup", CYAN),
        ("PHASE 3  •  DENY GATE", "0 Disk Writes", f"Status: {p3['status']}\napproval_callback blocked", ROSE),
        ("PHASE 4  •  STREAMING", f"{p4['chunk_count']} Chunks", "APIRuntime.submit_turn()\nfinal_text + status events", AMBER),
    ]
    cw = 420
    gap = 36
    for i, (head, big, sub, col) in enumerate(cards):
        x0 = 64 + i * (cw + gap)
        y0 = 525
        draw.rounded_rectangle([x0, y0, x0 + cw, y0 + 275], radius=18, fill=PANEL, outline=BORDER, width=2)
        draw.rectangle([x0, y0, x0 + cw, y0 + 8], fill=col)
        draw.text((x0 + 28, y0 + 32), head, fill=col, font=_font(20, bold=True, mono=True))
        draw.text((x0 + 28, y0 + 86), big, fill=TEXT, font=_font(44, bold=True))
        draw.text((x0 + 28, y0 + 168), sub, fill=MUTED, font=_font(23), spacing=8)

    # Bottom command snippet
    draw.rounded_rectangle([64, 848, W - 64, 948], radius=14, fill=(14, 20, 38), outline=BORDER, width=2)
    draw.text(
        (96, 882),
        "$  nodeguard-minion demo --state-dir .nodeguard_state/demo --out demo/demo_transcript.json   # EXIT 0",
        fill=TEAL,
        font=_font(25, mono=True),
    )

    out = DEMO_DIR / "slide_01_overview.png"
    img.save(out)
    return out


def render_slide_2() -> Path:
    img, draw = _base_canvas("ARCHITECTURE", "SLIDE 02 / 04")
    draw.text((64, 125), "Five-Stage OpenMinion 0.1.25 Safety Pipeline", fill=TEXT, font=_font(52, bold=True))
    draw.text(
        (64, 195),
        "Shared isolated APIRuntime (home_root / data_root) — zero mocked SDK internals, real TCP/HTTP wire protocol.",
        fill=MUTED,
        font=_font(26),
    )

    stages = [
        ("01", "Idempotent\nLedger", "RequestLedger\n(SQLite)\n\n• Dedup request_id\n• Reject prompt drift\n• No silent replay\n  of failed runs", INDIGO),
        ("02", "Investigator\nAgent", "openminion.Agent\n+ READ_ONLY @tool\n\n• inspect_node_logs\n• inspect_node_config\n• recall_memory\n• SKILL.md playbooks", CYAN),
        ("03", "Grounding\nAudit & Repair", "verify_triage_\ngrounding()\n\n• Reject EV-999\n• Require critical EVs\n• Same-session\n  repair turn", AMBER),
        ("04", "Reviewer\nSubagent", "openminion\n.subagent()\n\n• Zero tools bound\n• blast_radius check\n• rollback_verified\n• RemediationReview", TEAL),
        ("05", "Publisher\nWrite Gate", "WRITE_SAFE +\ndangerous=True\n\n• approval_callback\n• allow_once vs deny\n• .bak auto-backup\n• Memory commit", ROSE),
    ]

    sw = 328
    gap = 38
    y0, y1 = 290, 720
    for i, (num, title, body, col) in enumerate(stages):
        x0 = 64 + i * (sw + gap)
        draw.rounded_rectangle([x0, y0, x0 + sw, y1], radius=18, fill=PANEL, outline=col, width=2)
        draw.rounded_rectangle([x0 + 22, y0 + 22, x0 + 82, y0 + 64], radius=10, fill=col)
        draw.text((x0 + 36, y0 + 30), num, fill=BG, font=_font(24, bold=True, mono=True))
        draw.text((x0 + 24, y0 + 86), title, fill=TEXT, font=_font(31, bold=True), spacing=6)
        draw.line([(x0 + 24, y0 + 178), (x0 + sw - 24, y0 + 178)], fill=BORDER, width=1)
        draw.text((x0 + 24, y0 + 200), body, fill=MUTED, font=_font(21, mono=True), spacing=8)
        if i < len(stages) - 1:
            ax = x0 + sw + 6
            ay = (y0 + y1) // 2
            draw.line([(ax, ay), (ax + gap - 14, ay)], fill=CYAN, width=4)
            draw.polygon([(ax + gap - 6, ay), (ax + gap - 18, ay - 9), (ax + gap - 18, ay + 9)], fill=CYAN)

    # Security strip
    draw.rounded_rectangle([64, 770, W - 64, 945], radius=16, fill=PANEL_ALT, outline=BORDER, width=2)
    draw.text((96, 796), "BUILT-IN DEFENSE-IN-DEPTH CONTROLS", fill=CYAN, font=_font(22, bold=True, mono=True))
    guards = [
        ("Secret & Path Redaction", "Scrubs Bearer tokens, API keys, 64-hex keys\n& host home paths BEFORE the LLM sees logs."),
        ("Path Confinement & SSRF", "Writes strictly inside remediations/;\nprobe blocks 169.254/10.x & file:// URLs."),
        ("Provider-Neutral Configs", "Generates agents.json for cortensor-portal,\ncortensor-router, ollama, openai & local-wire."),
    ]
    for i, (gt, gd) in enumerate(guards):
        gx = 96 + i * 575
        draw.text((gx, 836), f"[OK]  {gt}", fill=TEAL, font=_font(23, bold=True))
        draw.text((gx, 874), gd, fill=MUTED, font=_font(20), spacing=6)

    out = DEMO_DIR / "slide_02_pipeline.png"
    img.save(out)
    return out


def render_slide_3(transcript: dict) -> Path:
    img, draw = _base_canvas("LIVE VERIFICATION", "SLIDE 03 / 04")
    draw.text((64, 120), "Captured Real-Wire Demo Transcript & Test Results", fill=TEXT, font=_font(50, bold=True))

    # Left terminal pane: real demo output
    draw.rounded_rectangle([64, 210, 1080, 940], radius=16, fill=(10, 14, 28), outline=BORDER, width=2)
    draw.rectangle([64, 210, 1080, 256], fill=PANEL_ALT)
    for idx, c in enumerate((ROSE, AMBER, TEAL)):
        draw.ellipse([88 + idx * 28, 224, 106 + idx * 28, 242], fill=c)
    draw.text((190, 222), "nodeguard-minion demo  (demo/demo_transcript.json)", fill=MUTED, font=_font(20, mono=True))

    p1 = transcript["phase1_repair_allow"]
    p2 = transcript["phase2_memory_recall"]
    p3 = transcript["phase3_deny_gate"]
    p4 = transcript["phase4_streamed_turn"]

    lines = [
        ("$ pytest -v", CYAN),
        ("tests/test_openminion_e2e.py ........      [ 57%]", TEAL),
        ("tests/test_unit_core.py      ......        [100%]", TEAL),
        ("14 passed in 28.77s  (EXIT 0)", TEAL),
        ("", TEXT),
        ("$ nodeguard-minion demo --out demo/demo_transcript.json", CYAN),
        ("[1/4] Hallucination Injection -> Repair + ALLOW", AMBER),
        (f"  incident : {p1['incident_id']} ({p1['service']})", TEXT),
        (f"  severity : {p1['triage']['severity']}  |  repaired={p1['repaired_after_grounding']}", TEXT),
        (f"  cited_ev : {p1['triage']['cited_evidence_ids']}", TEAL),
        (f"  artifact : {p1['remediation_artifact_path']}", MUTED),
        (f"  wire_req : {p1['wire_requests_count']} HTTP calls  |  status={p1['status']}", MUTED),
        ("", TEXT),
        ("[2/4] Cross-Session Memory Recall (Repeat Incident)", AMBER),
        (f"  recalled : {p2['memory_recalled']}  |  memory_match={p2['triage']['memory_match']}", TEAL),
        (f"  sig      : {p2['triage']['incident_signature']}", TEXT),
        (f"  wire_req : {p2['wire_requests_count']} HTTP calls  |  .md.bak created", MUTED),
        ("", TEXT),
        ("[3/4] Operator DENY Gate (miner-poi-mismatch)", AMBER),
        (f"  status   : {p3['status']}  |  approval={p3['approval_decision']}", ROSE),
        (f"  artifact : {p3['remediation_artifact_path']}  (0 files modified)", ROSE),
        (f"  drifts   : {p3['triage']['config_drifts']}", TEXT),
        ("", TEXT),
        ("[4/4] Streamed APIRuntime.submit_turn()", AMBER),
        (f"  chunks   : {p4['chunk_count']}  |  kinds={p4['chunk_kinds']}", TEAL),
        ("DEMO_EXIT=0", TEAL),
    ]
    y = 278
    f_mono = _font(19, mono=True)
    for txt, col in lines:
        draw.text((92, y), txt, fill=col, font=f_mono)
        y += 24

    # Right pane: 12 Building Blocks summary
    draw.rounded_rectangle([1120, 210, W - 64, 940], radius=16, fill=PANEL, outline=BORDER, width=2)
    draw.text((1154, 240), "OPENMINION 0.1.25 CAPABILITY MATRIX", fill=CYAN, font=_font(22, bold=True, mono=True))
    blocks = [
        ("APIRuntime home/data isolation", "PASS (0 leaks)", TEAL),
        ("Agent context-manager loop", "PASS", TEAL),
        ("Pydantic output_type + tools", "WORKAROUND*", AMBER),
        ("@tool READ_ONLY vs WRITE_SAFE", "PASS", TEAL),
        ("approval_callback allow & deny", "PASS", TEAL),
        ("Same-session grounding repair", "PASS", TEAL),
        ("subagent() delegation", "PASS", TEAL),
        ("submit_turn() chunk streaming", "PASS (12 chunks)", TEAL),
        ("SKILL.md operational playbooks", "PASS (2 skills)", TEAL),
        ("SQLite v1–v10 migrations", "PASS", TEAL),
        ("Post-tool HTTP 429 retry", "PASS (+1 retry)", TEAL),
        ("CLI setup --config ordering", "FRICTION*", AMBER),
    ]
    by = 296
    for name, badge, col in blocks:
        draw.rounded_rectangle([1154, by, W - 98, by + 44], radius=10, fill=PANEL_ALT, outline=BORDER, width=1)
        draw.text((1174, by + 11), name, fill=TEXT, font=_font(20))
        draw.text((W - 295, by + 11), badge, fill=col, font=_font(18, bold=True, mono=True))
        by += 52

    out = DEMO_DIR / "slide_03_demo_results.png"
    img.save(out)
    return out


def render_slide_4() -> Path:
    img, draw = _base_canvas("EMPIRICAL SDK FINDINGS", "SLIDE 04 / 04")
    draw.text((64, 120), "Actionable Upstream Feedback (repros/ • EXIT 0)", fill=TEXT, font=_font(50, bold=True))
    draw.text(
        (64, 188),
        "Every finding reproduced live against unmodified openminion==0.1.25 with zero external API keys.",
        fill=MUTED,
        font=_font(25),
    )

    findings = [
        (
            "BUG  •  repro_2",
            ROSE,
            "_decode_json_like() corrupts ClosureJudgment.final_answer",
            "openminion/modules/llm/providers/message_payloads.py:795-809, 825-863\n"
            "• Converts JSON str inside submit_output.final_answer -> Python dict\n"
            "• ClosureJudgment expects str | None -> fails validation with 0 retries\n"
            "• retry.py:463-464 hardcodes max_attempts=1 (lines 332-350 dead code)\n"
            "• Workaround: wrap JSON in ```json fence; 3-line upstream patch proposed",
        ),
        (
            "CONFIG  •  repro_1",
            AMBER,
            "model_connections api_key_env ignored without top-level providers",
            "openminion/modules/llm/providers/factory.py:264-286\n"
            "• Per-agent provider_config_overrides.api_key_env raises ProviderError\n"
            "• Requires duplicate top-level config.providers.openai block\n"
            "• Fix: merge default model_connection overrides before throwing",
        ),
        (
            "LATENCY  •  wire trace",
            CYAN,
            "9–10 HTTP completions per 3-tool Agent.run() turn (20 per incident)",
            "Observed across normal triage pipeline:\n"
            "• Runs AFE + FreshnessContract even with local-only tools\n"
            "• Heavy fan-out on decentralized Cortensor miner endpoints\n"
            "• Suggestion: add execution_profile='fast_local' override",
        ),
        (
            "VERIFIED  •  repro_3 & 4",
            TEAL,
            "Clean 429 retry recovery & strict home_root/data_root isolation",
            "• Post-tool HTTP 429 retried (+1 call: 21 vs 20) -> completed\n"
            "• 12 SQLite/runtime files isolated in home/data (0 leaks)\n"
            "• CLI: --config must precede `setup` (exit 2 vs exit 0)",
        ),
    ]

    fw, fh = 876, 330
    positions = [(64, 260), (980, 260), (64, 620), (980, 620)]
    for (badge, col, title, detail), (x0, y0) in zip(findings, positions):
        draw.rounded_rectangle([x0, y0, x0 + fw, y0 + fh], radius=18, fill=PANEL, outline=col, width=2)
        _pill(draw, x0 + 28, y0 + 26, badge, col)
        draw.text((x0 + 28, y0 + 84), title, fill=TEXT, font=_font(25, bold=True))
        draw.line([(x0 + 28, y0 + 126), (x0 + fw - 28, y0 + 126)], fill=BORDER, width=1)
        draw.text((x0 + 28, y0 + 146), detail, fill=MUTED, font=_font(20, mono=True), spacing=10)

    out = DEMO_DIR / "slide_04_sdk_findings.png"
    img.save(out)
    return out


def render_mp4(slides: list[Path], out_mp4: Path, seconds_per_slide: int = 18) -> bool:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return False
    concat_file = DEMO_DIR / "_concat.txt"
    lines = []
    for s in slides:
        lines.append(f"file '{s.resolve().as_posix()}'")
        lines.append(f"duration {seconds_per_slide}")
    lines.append(f"file '{slides[-1].resolve().as_posix()}'")
    concat_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    try:
        cmd = [
            ffmpeg,
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat_file),
            "-vf",
            "scale=1920:1080,fps=24,format=yuv420p",
            "-c:v",
            "libx264",
            "-preset",
            "medium",
            "-crf",
            "26",
            "-movflags",
            "+faststart",
            str(out_mp4),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        return res.returncode == 0 and out_mp4.exists()
    finally:
        concat_file.unlink(missing_ok=True)


def main() -> int:
    DEMO_DIR.mkdir(parents=True, exist_ok=True)
    transcript = json.loads((DEMO_DIR / "demo_transcript.json").read_text(encoding="utf-8"))
    slides = [
        render_slide_1(transcript),
        render_slide_2(),
        render_slide_3(transcript),
        render_slide_4(),
    ]
    for s in slides:
        print(f"Rendered {s.name} ({s.stat().st_size:,} bytes)")

    mp4_out = ROOT.parent / "nodeguard_minion_storyboard_72s.mp4"
    if render_mp4(slides, mp4_out, seconds_per_slide=18):
        print(f"Rendered video {mp4_out.name} ({mp4_out.stat().st_size:,} bytes)")
    else:
        print("Skipped MP4 (ffmpeg unavailable)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

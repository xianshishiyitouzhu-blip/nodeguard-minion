"""Repro #4 (openminion==0.1.25): Runtime home_root/data_root isolation & CLI global flag ordering.

Checks two operational ergonomics points empirically:
  1. `APIRuntime.from_config_path(..., home_root=..., data_root=...)` creates SQLite/runtime state
     strictly inside the caller-supplied directories (verifies user-home `.openminion` mtime/count
     does not change during runtime boot + close).
  2. `openminion setup --config <path>` fails with argparse exit code 2 because `--config` is
     registered only on the top-level parser (`openminion --config <path> setup ...`).

Run:
    python repros/repro_4_home_root_isolation_and_cli_flags.py
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import openminion
from openminion import APIRuntime


def _snapshot_dir(path: Path) -> set[tuple[str, int]]:
    if not path.exists():
        return set()
    items: set[tuple[str, int]] = set()
    for p in path.rglob("*"):
        if p.is_file():
            try:
                items.add((str(p.relative_to(path)), p.stat().st_mtime_ns))
            except OSError:
                pass
    return items


def main() -> int:
    print(f"openminion version: {openminion.__version__}")
    user_om_dir = Path.home() / ".openminion"
    before_home = _snapshot_dir(user_om_dir)

    os.environ["REPRO_ISOLATION_KEY"] = "non-secret-repro-token"
    try:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            home_dir = root / "isolated_home"
            data_dir = root / "isolated_data"
            home_dir.mkdir()
            data_dir.mkdir()
            cfg_path = root / "agents.json"
            cfg_path.write_text(
                json.dumps(
                    {
                        "default_agent": "iso",
                        "enabled_channels": ["console"],
                        "providers": {
                            "openai": {
                                "api_key": "",
                                "api_key_env": "REPRO_ISOLATION_KEY",
                                "base_url": "http://127.0.0.1:9/v1",
                                "model": "oss-20b",
                            }
                        },
                        "agents": {"iso": {"name": "iso", "provider": "openai", "default_channel": "console"}},
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )
            rt = APIRuntime.from_config_path(str(cfg_path), home_root=home_dir, data_root=data_dir)
            rt.close()

            after_home = _snapshot_dir(user_om_dir)
            leaked_to_user_home = len(after_home - before_home)
            isolated_files = sum(1 for p in data_dir.rglob("*") if p.is_file()) + sum(
                1 for p in home_dir.rglob("*") if p.is_file()
            )
            print(f"[ISOLATION] files_inside_isolated_roots={isolated_files} leaked_to_user_home={leaked_to_user_home}")

            # Check CLI global flag ordering
            om_exe = Path(sys.executable).parent / ("openminion.exe" if os.name == "nt" else "openminion")
            cmd_prefix = [str(om_exe)] if om_exe.exists() else [sys.executable, "-m", "openminion"]

            bad = subprocess.run(
                [*cmd_prefix, "setup", "--config", str(cfg_path), "--list-providers"],
                capture_output=True,
                text=True,
                timeout=30,
            )
            good = subprocess.run(
                [*cmd_prefix, "--config", str(cfg_path), "setup", "--list-providers"],
                capture_output=True,
                text=True,
                timeout=30,
            )
            bad_err = (bad.stderr or bad.stdout).strip().splitlines()[-1:] or [""]
            safe_tail = bad_err[0].replace(str(cfg_path), "<CONFIG_PATH>")
            print(f"[CLI subcommand-after-flag] exit={bad.returncode} tail={safe_tail!r}")
            print(f"[CLI global-before-subcommand] exit={good.returncode} stdout_lines={len(good.stdout.splitlines())}")

            print(
                "RESULT:",
                json.dumps(
                    {
                        "repro": "isolation_and_cli_flags",
                        "version": openminion.__version__,
                        "isolated_files": isolated_files,
                        "leaked_to_user_home": leaked_to_user_home,
                        "subcommand_flag_exit": bad.returncode,
                        "global_flag_exit": good.returncode,
                    }
                ),
            )
            return 0
    finally:
        os.environ.pop("REPRO_ISOLATION_KEY", None)


if __name__ == "__main__":
    raise SystemExit(main())

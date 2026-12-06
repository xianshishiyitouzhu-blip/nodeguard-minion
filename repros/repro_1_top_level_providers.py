"""Repro #1 (openminion==0.1.25): Per-agent model_connections api_key_env ignored without top-level providers.

Expected:
    Declaring `provider_config_overrides.api_key_env = "OPENAI_COMPATIBLE_API_KEY"` under
    `agents.<id>.model_connections.<conn>` (mirroring `openminion setup` output for
    `custom-openai-compatible` / `cortensor-portal`) should let `APIRuntime.from_config_path()`
    initialize without requiring a duplicate top-level `providers.openai` block or `OPENAI_API_KEY`.

Observed on openminion==0.1.25:
    `build_runtime_llm_handle()` in `openminion/modules/llm/providers/factory.py:264-286` reads
    only top-level `config.providers.openai` and raises `ProviderError: OpenAI provider selected
    but API key is missing. Set providers.openai.api_key or export OPENAI_API_KEY.`

Run:
    python repros/repro_1_top_level_providers.py
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

import openminion
from openminion import APIRuntime, ProviderError


def _base_config(include_top_level_providers: bool) -> dict[str, object]:
    cfg: dict[str, object] = {
        "default_agent": "repro",
        "enabled_channels": ["console"],
        "agents": {
            "repro": {
                "name": "repro",
                "provider": "openai",
                "default_channel": "console",
                "model_connections": {
                    "custom-openai-compatible": {
                        "default": True,
                        "display_name": "Custom Endpoint",
                        "models": ["oss-20b"],
                        "provider": "openai",
                        "provider_config_overrides": {
                            "api_key": "",
                            "api_key_env": "CUSTOM_REPRO_API_KEY",
                            "base_url": "http://127.0.0.1:9/v1",
                        },
                    }
                },
            }
        },
    }
    if include_top_level_providers:
        cfg["providers"] = {
            "openai": {
                "api_key": "",
                "api_key_env": "CUSTOM_REPRO_API_KEY",
                "base_url": "http://127.0.0.1:9/v1",
                "model": "oss-20b",
            }
        }
    return cfg


def main() -> int:
    print(f"openminion version: {openminion.__version__}")
    old_openai = os.environ.pop("OPENAI_API_KEY", None)
    os.environ["CUSTOM_REPRO_API_KEY"] = "non-secret-repro-token"
    try:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            home_dir = root / "home"
            data_dir = root / "data"
            home_dir.mkdir()
            data_dir.mkdir()

            cfg_only_conn = root / "agents_conn_only.json"
            cfg_only_conn.write_text(json.dumps(_base_config(False), indent=2), encoding="utf-8")

            reproduced = False
            try:
                rt = APIRuntime.from_config_path(
                    str(cfg_only_conn), home_root=home_dir, data_root=data_dir
                )
                rt.close()
                print("[CASE A: model_connections only] UNEXPECTED PASS (bug may be fixed)")
            except ProviderError as exc:
                reproduced = True
                print(f"[CASE A: model_connections only] REPRODUCED ProviderError: {exc}")

            cfg_with_top = root / "agents_with_top_providers.json"
            cfg_with_top.write_text(json.dumps(_base_config(True), indent=2), encoding="utf-8")
            rt2 = APIRuntime.from_config_path(
                str(cfg_with_top), home_root=home_dir, data_root=data_dir
            )
            rt2.close()
            print("[CASE B: with top-level providers.openai] PASS (runtime booted cleanly)")

            summary = {"repro": "top_level_providers", "version": openminion.__version__, "reproduced": reproduced}
            print("RESULT:", json.dumps(summary))
            return 0
    finally:
        os.environ.pop("CUSTOM_REPRO_API_KEY", None)
        if old_openai is not None:
            os.environ["OPENAI_API_KEY"] = old_openai


if __name__ == "__main__":
    raise SystemExit(main())

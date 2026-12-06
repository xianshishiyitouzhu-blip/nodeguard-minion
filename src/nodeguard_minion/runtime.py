"""Provider-neutral OpenMinion 0.1.25 runtime configuration and lifecycle management."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from openminion import APIRuntime

SUPPORTED_PROVIDERS = (
    "local-wire",
    "cortensor-portal",
    "cortensor-router",
    "ollama",
    "openai",
)


def build_agents_config(
    *,
    provider: str = "local-wire",
    base_url: str | None = None,
    model: str | None = None,
    agent_id: str = "nodeguard",
    api_key_env: str | None = None,
    skill_paths: list[str] | None = None,
) -> dict[str, Any]:
    """Generate a valid OpenMinion 0.1.25 agents.json configuration dictionary."""
    if provider not in SUPPORTED_PROVIDERS:
        raise ValueError(f"Unsupported provider '{provider}'. Choose from: {SUPPORTED_PROVIDERS}")

    if provider == "cortensor-portal":
        conn_key = "cortensor-portal"
        om_provider = "openai"
        resolved_url = base_url or "https://api.cortensor.app/v1"
        resolved_model = model or "oss-20b"
        resolved_env = api_key_env or "CORTENSOR_API_KEY"
        overrides: dict[str, Any] = {
            "api_key": "",
            "api_key_env": resolved_env,
            "base_url": resolved_url,
            "timeout_seconds": 480,
            "provider_identity": {
                "model_family": "oss",
                "service_vendor": "cortensor",
                "transport_adapter": "openai_chat",
                "wire_protocol_family": "openai_chat_completions",
            },
        }
        display = "Cortensor Portal"
    elif provider == "cortensor-router":
        conn_key = "cortensor-router"
        om_provider = "cortensor"
        resolved_url = base_url or "http://127.0.0.1:8080/api/v2/completions"
        resolved_model = model or "gpt-oss-20b"
        resolved_env = api_key_env or "CORTENSOR_API_KEY"
        overrides = {
            "api_key": "",
            "api_key_env": resolved_env,
            "base_url": resolved_url,
        }
        display = "Cortensor Router (direct)"
    elif provider == "ollama":
        conn_key = "ollama"
        om_provider = "ollama"
        resolved_url = base_url or "http://127.0.0.1:11434"
        resolved_model = model or "llama3.1"
        overrides = {"base_url": resolved_url}
        display = "Ollama Local"
    elif provider == "openai":
        conn_key = "openai"
        om_provider = "openai"
        resolved_url = base_url or "https://api.openai.com/v1"
        resolved_model = model or "gpt-4.1-mini"
        resolved_env = api_key_env or "OPENAI_API_KEY"
        overrides = {
            "api_key": "",
            "api_key_env": resolved_env,
            "base_url": resolved_url,
        }
        display = "OpenAI"
    else:  # local-wire (real HTTP OpenAI-compatible localhost server)
        if not base_url:
            raise ValueError("base_url is required for provider='local-wire'")
        conn_key = "custom-openai-compatible"
        om_provider = "openai"
        resolved_url = base_url
        resolved_model = model or "cortensor-local-wire"
        resolved_env = api_key_env or "OPENAI_COMPATIBLE_API_KEY"
        overrides = {
            "api_key": "",
            "api_key_env": resolved_env,
            "base_url": resolved_url,
            "timeout_seconds": 30,
            "provider_identity": {
                "model_family": "unknown",
                "service_vendor": "nodeguard-local-wire",
                "transport_adapter": "openai_chat",
                "wire_protocol_family": "openai_chat_completions",
            },
        }
        display = "NodeGuard Local Wire Provider"

    agent_profile: dict[str, Any] = {
        "name": agent_id,
        "role": "Cortensor node & RPC incident triage specialist",
        "default_channel": "console",
        "provider": om_provider,
        "system_prompt": "",
        "thinking": "",
        "model_connections": {
            conn_key: {
                "default": True,
                "display_name": display,
                "models": [resolved_model],
                "provider": om_provider,
                "provider_config_overrides": overrides,
            }
        },
    }

    top_providers: dict[str, Any] = {}
    if om_provider == "openai":
        top_providers["openai"] = {
            "api_key": "",
            "api_key_env": resolved_env,
            "base_url": resolved_url,
            "model": resolved_model,
        }
    elif om_provider == "cortensor":
        top_providers["cortensor"] = {
            "api_key": "",
            "api_key_env": resolved_env,
            "base_url": resolved_url,
            "model": resolved_model,
        }
    elif om_provider == "ollama":
        top_providers["ollama"] = {
            "base_url": resolved_url,
            "model": resolved_model,
        }

    cfg: dict[str, Any] = {
        "default_agent": agent_id,
        "enabled_channels": ["console"],
        "providers": top_providers,
        "action_policy": {
            "mode": "auto",
            "default_action": "require_confirm",
            "allow_read_only_without_prompt": True,
            "rules": [],
            "affirmative_tokens": ["yes", "y", "confirm", "allow"],
            "negative_tokens": ["no", "n", "deny", "cancel", "stop"],
        },
        "agents": {agent_id: agent_profile},
    }
    if skill_paths:
        cfg["module_configs"] = {"skills": {"paths": skill_paths}}
    return cfg


def write_agents_config(path: str | Path, config: dict[str, Any]) -> Path:
    """Persist an agents.json configuration file safely."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    return target


def open_isolated_runtime(
    *,
    config_path: str | Path,
    state_root: str | Path,
) -> APIRuntime:
    """Create a shared OpenMinion APIRuntime isolated inside state_root."""
    root = Path(state_root).resolve()
    home_root = root / "om_home"
    data_root = root / "om_data"
    home_root.mkdir(parents=True, exist_ok=True)
    data_root.mkdir(parents=True, exist_ok=True)

    # Provide a non-sensitive dummy credential only for local wire endpoint runs
    if "OPENAI_COMPATIBLE_API_KEY" not in os.environ:
        os.environ["OPENAI_COMPATIBLE_API_KEY"] = "nodeguard-local-wire-key"

    return APIRuntime.from_config_path(
        str(Path(config_path).resolve()),
        home_root=home_root,
        data_root=data_root,
    )


def load_skill_playbooks(skills_dir: str | Path) -> dict[str, str]:
    """Load OpenMinion SKILL.md playbooks from disk, keyed by skill directory name."""
    root = Path(skills_dir)
    loaded: dict[str, str] = {}
    if not root.exists():
        return loaded
    for skill_file in sorted(root.glob("*/SKILL.md")):
        loaded[skill_file.parent.name] = skill_file.read_text(encoding="utf-8")
    return loaded

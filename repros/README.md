# Standalone OpenMinion `0.1.25` Diagnostic Repros

Every script in this directory executes unmodified **`openminion==0.1.25`** with **zero external API keys** and **zero paid calls** (local `127.0.0.1` HTTP/1.1 wire server where network I/O is exercised).

| Script | Behavior Tested | Verdict on `openminion==0.1.25` |
|---|---|---|
| [`repro_1_top_level_providers.py`](repro_1_top_level_providers.py) | `agents.<id>.model_connections.<conn>.provider_config_overrides.api_key_env` without duplicate top-level `providers.openai` | **Reproduced (`ProviderError`)** — passes when top-level `providers.openai` is supplied |
| [`repro_2_decode_json_like_closure_bug.py`](repro_2_decode_json_like_closure_bug.py) | `_decode_json_like()` in `message_payloads.py:795-809` parsing raw JSON `str` inside `ClosureJudgment.final_answer` into a `dict` (plus zero-retry closure failure & plain-text `submit_output` fallback) | **Reproduced (`AgentOutputValidationError`)** — passes when JSON answer is wrapped in a markdown fence |
| [`repro_3_429_after_tool.py`](repro_3_429_after_tool.py) | Transient HTTP `429 rate_limit_exceeded` immediately after a local `@tool` call returns | **Recovered cleanly (`PASS`)** — automatic `+1` retry (`21` wire calls vs `20`), zero orphaned partial writes |
| [`repro_4_home_root_isolation_and_cli_flags.py`](repro_4_home_root_isolation_and_cli_flags.py) | `home_root`/`data_root` filesystem isolation + CLI `--config` flag ordering | **Isolation `PASS` (`0` leaks to `~/.openminion`)**; **CLI flag ordering reproduced (`exit 2` vs `exit 0`)** |

## Run All Repros

```bash
# macOS / Linux
PYTHONPATH=src python repros/repro_1_top_level_providers.py
PYTHONPATH=src python repros/repro_2_decode_json_like_closure_bug.py
PYTHONPATH=src python repros/repro_3_429_after_tool.py
PYTHONPATH=src python repros/repro_4_home_root_isolation_and_cli_flags.py
```

```powershell
# Windows PowerShell
$env:PYTHONPATH = "src"
python repros\repro_1_top_level_providers.py
python repros\repro_2_decode_json_like_closure_bug.py
python repros\repro_3_429_after_tool.py
python repros\repro_4_home_root_isolation_and_cli_flags.py
```

"""Offline UI fixture. Real Python plugin settings handler; no gateway, auth or model calls."""

import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

if Path(os.environ["HERMES_HOME"]).name != "test-orchestrator-home":
    raise RuntimeError("use a disposable home")
from hermes_cli import inventory as picker

from engine import routes
from engine.plugin import attach

p = json.load(sys.stdin)


def inventory(*args, **kw):
    payload = {
        "providers": [
            {"slug": "openai-codex", "name": "Codex", "models": ["gpt-6.3-astra"]},
            {
                "slug": "claude-subscription-directsdk-experimental",
                "name": "Claude Code (subscription)",
                "models": ["claude-opus-5-6[1m]"],
            },
            {
                "slug": "anthropic",
                "name": "Anthropic",
                "models": ["claude-opus-5-6[1m]"],
            },
            {
                "slug": "custom:studio",
                "name": "Local Models",
                "models": ["Qwen4-Demo", "other", "Beta", "Alpha", "zed", "atlas"],
                "capabilities": {
                    "other": {"reasoning": False},
                    "Qwen4-Demo": {
                        "reasoning": True,
                        "reasoning_efforts": ["low", "high"],
                    },
                },
            },
        ]
    }

    if p["session_id"] == "changed-levels":
        payload["providers"][0]["capabilities"] = {
            "gpt-6.3-astra": {"reasoning": False}
        }
    if p["session_id"] == "similar":
        payload["providers"].append(
            {
                "slug": "custom:lab",
                "name": "Local Models",
                "models": ["Qwen4-Demo", "unusually-long-model-name-" * 5],
            }
        )
    return payload


picker.build_models_payload = inventory

methods = {}
attach(
    SimpleNamespace(
        register_command=lambda *a, **k: None,
        register_rpc=methods.__setitem__,
        register_tool=lambda *a, **k: None,
        register_hook=lambda *a: None,
    )
)
if p["session_id"] == "limit":
    routes.ceiling = lambda: 3
# Pin the display order independent of the installed model metadata database.
dates = {
    "Qwen4-Demo": "2026-03-01",
    "Alpha": "2026-01-15",
    "Beta": "2026-01-15",
    "gpt-6.3-astra": "2026-09-01",
}
routes._release_date = lambda provider, model: dates.get(model)
result = methods["settings"](p, session_id=p["session_id"])
print(json.dumps(result))

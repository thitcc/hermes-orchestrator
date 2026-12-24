"""Offline UI fixture. Real Python plugin settings handler; no gateway, auth or model calls."""

import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

if Path(os.environ["HERMES_HOME"]).name != "test-orchestrator-home":
    raise RuntimeError("use a disposable home")
from hermes_cli import inventory as picker

from engine.plugin import attach


def inventory(*args, **kw):
    return {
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
                "models": ["Qwen4-Demo", "other"],
            },
        ]
    }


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
p = json.load(sys.stdin)
print(json.dumps(methods["settings"](p, session_id=p["session_id"])))

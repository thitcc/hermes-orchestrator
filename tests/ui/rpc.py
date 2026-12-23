"""Offline UI fixture. Real Python plugin settings handler; no gateway, auth or model calls."""

import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

if Path(os.environ["HERMES_HOME"]).name != "test-orchestrator-home":
    raise RuntimeError("use a disposable home")
from engine.plugin import attach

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

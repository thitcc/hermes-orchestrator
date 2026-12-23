"""Instrument a disposable Desktop checkout only. No edits to tracked source."""

import sys
import tempfile
from pathlib import Path

root = Path(sys.argv[1]).resolve(strict=True)
if (
    not root.is_relative_to(Path(tempfile.gettempdir()).resolve())
    or (root / ".git").exists()
):
    raise SystemExit("Use a clean git archive in TMPDIR, not a live checkout.")
app = root / "apps/desktop"
base = app / "src/test/portal-composer-alignment.fixture.tsx"
target = app / "src/test/orch-qa.tsx"
loader = """import source from './orchestrator.js?raw'
import { loadRuntimePlugin } from '@/contrib/runtime-loader'
import { host } from '@hermes/plugin-sdk'
import { emitGatewayEvent } from '@/contrib/events'
window.orchEvent=emitGatewayEvent
host.request=(...args)=>window.rpc(...args)
loadRuntimePlugin(source,'hermes-orchestrator',{defaultEnabled:true}).then(id=>document.documentElement.dataset.orch=id||'failed')
"""
body = base.read_text()
assert "document.documentElement.dataset.shell" in body
body = (
    body.replace(
        "document.documentElement.dataset.shell",
        loader + "\ndocument.documentElement.dataset.shell",
        1,
    )
    .replace("'deepseek-v4.1-flash'", "'gpt-6.3-astra'")
    .replace("'deepseek'", "'openai-codex'")
    .replace("paddingTop: '300px'", "height:'100dvh',paddingTop:'calc(100dvh - 245px)'")
)
with target.open("x") as out:
    out.write(body)
with (app / "orch.html").open("x") as out:
    out.write(
        '<!doctype html><html><head><link rel="icon" href="data:,"><meta name="viewport" content="width=device-width,initial-scale=1"></head><body><div id="root"></div><script type="module" src="/src/test/orch-qa.tsx"></script></body></html>'
    )
with (app / "src/test/orchestrator.js").open("xb") as out:
    out.write((Path(__file__).resolve().parents[2] / "desktop/plugin.js").read_bytes())

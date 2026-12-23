from pathlib import Path

from engine import routes


def test_desktop_entry_points_match():
    root = Path(__file__).resolve().parents[1]
    single = root / "ui/hermes-orchestrator/plugin.js"
    assert (
        single.is_file()
        and single.read_bytes() == (root / "desktop/plugin.js").read_bytes()
    )


def test_local_route_is_unambiguous():
    provider = {"name": "Example", "models": {"qwen4-mini": {}, "other": {}}}
    assert routes.local_route([provider]) == ("custom:Example", "qwen4-mini")
    assert routes.local_route([]) is None
    assert routes.local_route([provider, dict(provider, name="Other")]) is None
    assert routes.local_route([dict(provider, models={"qwen40": {}})]) is None

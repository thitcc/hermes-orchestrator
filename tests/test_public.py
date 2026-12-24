from pathlib import Path

from engine import routes


def test_desktop_entry_points_match():
    root = Path(__file__).resolve().parents[1]
    single = root / "ui/hermes-orchestrator/plugin.js"
    assert (
        single.is_file()
        and single.read_bytes() == (root / "desktop/plugin.js").read_bytes()
    )


def test_local_route_is_unambiguous(monkeypatch):
    provider = {
        "slug": "custom:example",
        "name": "Example",
        "models": {"qwen4-mini": {}, "other": {}},
    }
    rows = [provider]
    monkeypatch.setattr(routes, "providers", lambda: rows)
    assert routes.resolve("qwen") == ("custom:example", "qwen4-mini")
    rows.append(dict(provider, slug="custom:other"))
    assert not routes.resolve("qwen")
    rows[:] = [dict(provider, models={"qwen40": {}})]
    assert not routes.resolve("qwen")

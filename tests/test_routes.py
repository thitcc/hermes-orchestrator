import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

import pytest


def test_route(tmp_path):
    from engine import routes as r

    a, b = "local-a", "local-b"
    db = tmp_path / "prefs.db"
    assert not r.read(db, a)["enabled"]
    assert r.update(db, "neon", 0, {"effort": "xhigh"})["effort"] == "xhigh"
    for invalid in ({"lead_effort": "bogus"}, {"executor": "astra", "effort": "bogus"}):
        with pytest.raises(ValueError):
            r.update(db, "reject", 0, invalid)
    assert (
        r.update(
            db,
            a,
            0,
            {"enabled": True, "lead": "qwen", "executor": "astra", "effort": "low"},
        )["version"]
        == 1
    )
    with ThreadPoolExecutor(4) as pool:
        assert (
            list(pool.map(lambda key: r.read(db, key)["enabled"], [a, b] * 20))
            == [True, False] * 20
        )
    assert r.read(db, b)["executor"] == "neon"
    for bad in (
        {"lead": "neon"},
        {"executor": "paid"},
        {"enabled": 1},
        {"pos": [0, 5]},
        {"pos": [0, float("nan")]},
        {"effort": "invalid"},
        {"session_id": "local-b"},
    ):
        with pytest.raises(ValueError):
            r.update(db, a, 1, bad)
    with pytest.raises(ValueError, match="conflict"):
        r.update(db, a, 0, {"executor": "opus"})
    snap = r.read(db, a)
    r.update(db, a, 1, {"executor": "opus", "floating": True, "pos": [0.5, 0.2]})
    with ThreadPoolExecutor(2) as pool:

        def write_one(i):
            try:
                return r.update(db, b, 0, {"executor": i})["version"]
            except ValueError:
                return 0

        assert sorted(pool.map(write_one, ["astra", "opus"])) == [0, 1]
    assert snap["executor"] == "astra" and r.read(db, a)["executor"] == "opus"


def test_limit_loader_error_is_not_an_empty_config(monkeypatch):
    from hermes_cli import config

    from engine import routes

    def unreadable():
        raise OSError("fixture")

    monkeypatch.setattr(config, "load_config_readonly", unreadable)
    assert routes.ceiling() == 0


def test_inventory_and_limits_do_not_block_other_writers(tmp_path, monkeypatch):
    from engine import routes as r

    db = tmp_path / "prefs"
    inventory = r.providers()

    def unlocked(value):
        with closing(sqlite3.connect(db, timeout=0)) as other:
            other.execute("BEGIN IMMEDIATE")
        return value

    monkeypatch.setattr(r, "providers", lambda: unlocked(inventory))
    monkeypatch.setattr(r, "ceiling", lambda: unlocked(4))
    saved = r.update(db, "a", 0, {"enabled": True, "children": 2})
    assert saved["enabled"] and saved["effective_children"] == 2


def test_catalog_and_pinned_preferences(tmp_path, monkeypatch):
    from engine import routes as r

    assert hasattr(r, "catalog")
    data = [
        {
            "slug": "custom:studio",
            "name": "GPU Host",
            "models": ["Qwen4-Demo", "other"],
        },
        {"slug": "anthropic", "models": ["claude-opus-5-6[1m]"]},
    ]
    monkeypatch.setattr(r, "providers", lambda: data)
    assert not r.resolve("opus") and r.resolve("qwen") == (
        "custom:studio",
        "Qwen4-Demo",
    )
    db = tmp_path / "prefs"
    monkeypatch.setattr(r, "ceiling", lambda: 4)
    out = r.update(db, "a", 0, {"lead": "qwen", "children": 3, "enabled": True})
    assert out["lead"] == "custom:studio/Qwen4-Demo" and out["effective_children"] == 3
    data[0]["slug"] = "custom:changed"
    assert not r.resolve(out["lead"])
    monkeypatch.setattr(r, "ceiling", lambda: 2)
    assert r.read(db, "a")["effective_children"] == 2
    for bad in [0, True, 3, 1.5]:
        with pytest.raises(ValueError):
            r.update(db, "a", 1, {"children": bad})
    assert r.update(db, "a", 1, {"children": None})["children"] is None
    assert r.read(db, "b")["version"] == 0
    with pytest.raises(ValueError):
        r.update(db, "a", 2, {"lead": "unknown/Model"})


@pytest.mark.parametrize("role,dial", [("lead", "lead_effort"), ("executor", "effort")])
def test_unpinned_legacy_route_requires_confirmation(tmp_path, role, dial):
    from engine import routes as r

    db = tmp_path / "legacy"
    with closing(sqlite3.connect(db)) as con, con:
        con.execute(
            "CREATE TABLE preferences(id TEXT PRIMARY KEY,ver INTEGER NOT NULL,prefs TEXT NOT NULL)"
        )
        con.execute(
            "INSERT INTO preferences VALUES(?,?,?)",
            ("a", 1, json.dumps(r.DEFAULT | {"enabled": True, role: "qwen"})),
        )
    assert not r.read(db, "a")["enabled"]
    before = r.update(db, "a", 1, {"enabled": False, "hidden": True})
    assert before[role] == "qwen" and not before["enabled"]
    for changes in ({"enabled": True}, {dial: "low"}, {role: "qwen", "enabled": True}):
        with pytest.raises(ValueError, match="provider/model"):
            r.update(db, "a", 2, changes)
        assert r.read(db, "a") == before
    pin = "custom:studio/Qwen4-Demo"
    selected = r.update(db, "a", 2, {role: pin, dial: "low"})
    assert not selected["enabled"] and selected[role] == pin
    again = r.update(db, "a", 3, {"enabled": True})
    assert again["enabled"] and again[role] == pin and again[dial] == "low"
    with closing(sqlite3.connect(db)) as con:
        assert not json.loads(
            con.execute("SELECT prefs FROM preferences").fetchone()[0]
        )["enabled"]


def test_release_dates_offline_per_exact_pin(monkeypatch):
    from types import SimpleNamespace

    from agent import models_dev

    from engine import routes

    model = "Vendor/Model[1m]"
    rows = [
        {"slug": "alpha", "models": [model, "missing", "broken", "short"]},
        {"slug": "beta", "models": [model]},
    ]
    monkeypatch.setattr(routes, "providers", lambda: rows)
    calls = []

    def info(provider, name, *, allow_network, config):
        calls.append((provider, name, allow_network))
        if name == "broken":
            raise OSError("bad cache")
        if name == "missing":
            return None
        if name == "short":
            return SimpleNamespace(release_date="20250101")
        return SimpleNamespace(
            release_date="2024-02-29" if provider == "alpha" else "2025-02-29"
        )

    monkeypatch.setattr(models_dev, "get_model_info", info)
    options = routes.catalog()
    assert {pin: item["release_date"] for pin, item in options.items()} == {
        "alpha/" + model: "2024-02-29",
        "beta/" + model: None,
        "alpha/missing": None,
        "alpha/broken": None,
        "alpha/short": None,
        "neon": None,
    }
    assert calls == [
        (row["slug"], name, False) for row in rows for name in row["models"]
    ]


def test_hermes_dials_use_native_offers_and_exact_entry_levels(monkeypatch):
    from engine import routes

    rows = routes.providers()
    monkeypatch.setattr(routes, "providers", lambda: rows)
    astra = "/".join(routes.MODELS["astra"])
    options = routes.catalog()
    levels = options[astra]["efforts"]
    assert {"low", "medium", "high", "xhigh", "max"} <= set(levels)
    # The generic picker exposes these; this route would send a different level.
    for unsupported in ("minimal", "none", "ultra"):
        assert not routes.resolve("astra", unsupported, options)
    rows[0]["api_mode"] = "codex_app_server"
    assert routes.resolve("astra", "ultra") == routes.MODELS["astra"]
    rows[0]["api_url"] = "https://not-codex.invalid/v1"
    assert not routes.resolve("astra", "persistent")


def test_declared_efforts_do_not_enable_unavailable_dials(monkeypatch):
    from engine import routes

    caps = {
        "Qwen4-Demo": {"reasoning_efforts": ["low", "XHIGH", "bogus"]},
        "required": {
            "reasoning_efforts": ["none", "max"],
            "can_disable_reasoning": False,
        },
        "plain": {"reasoning": False, "reasoning_efforts": ["low"]},
        "bad": {"reasoning_efforts": "xhigh", "can_disable_reasoning": False},
        "hidden": {"tool_call": False},
    }
    row = {"slug": "custom:lab", "models": list(caps), "capabilities": caps}
    monkeypatch.setattr(routes, "providers", lambda: [row])
    options = routes.catalog()
    assert options["custom:lab/Qwen4-Demo"]["efforts"] == ["none", "low", "xhigh"]
    assert options["custom:lab/required"]["efforts"] == ["max"]
    assert options["custom:lab/plain"]["efforts"] == ["default"]
    assert "custom:lab/bad" not in options and "custom:lab/hidden" not in options


def test_partial_runtime_keeps_conservative_declared_levels(monkeypatch):
    from agent import reasoning_effort as runtime

    from engine import routes

    rows = routes.providers()
    rows[-1]["capabilities"] = {"Qwen4-Demo": {"reasoning_efforts": ["high", "xhigh"]}}
    monkeypatch.setattr(routes, "providers", lambda: rows)
    monkeypatch.delattr(runtime, "offered_effort_levels")
    opts = routes.catalog()
    assert opts["custom:studio/Qwen4-Demo"]["efforts"] == ["high"]
    assert opts["custom:studio/other"]["efforts"] == ["low", "medium", "high"]
    assert opts["neon"]["efforts"] == ["low", "medium", "high", "xhigh"]


def test_same_provider_extended_pins_are_independent_and_fail_closed(
    tmp_path, monkeypatch
):
    from engine import routes

    db = tmp_path / "prefs"
    rows = routes.providers()
    monkeypatch.setattr(routes, "providers", lambda: rows)
    saved = routes.update(
        db,
        "a",
        0,
        {"enabled": True, "lead_effort": "xhigh", "executor": "astra", "effort": "max"},
    )
    assert routes.read(db, "a") == saved
    assert routes.read(db, "b")["lead_effort"] == "high"
    with closing(sqlite3.connect(db)) as con:
        legacy = json.loads(
            con.execute("SELECT prefs FROM preferences WHERE id='a'").fetchone()[0]
        )
    assert not legacy["enabled"] and legacy["lead_effort"] == "high"
    for changes in (
        {"effort": "ultra"},
        {"lead_effort": "minimal"},
        {"executor": "neon"},
        {"lead_effort": "default"},
    ):
        with pytest.raises(routes.RouteError):
            routes.update(db, "a", 1, changes)
        assert routes.read(db, "a") == saved
    # A fresh inventory can invalidate a saved dial, never silently lower it.
    rows[0]["capabilities"] = {rows[0]["models"][0]: {"reasoning_efforts": ["high"]}}
    assert routes.resolve("astra", "xhigh") is None
    with pytest.raises(routes.RouteError):
        routes.update(db, "a", 1, {"effort": "high"})
    assert routes.read(db, "a") == saved
    assert not routes.update(db, "a", 1, {"enabled": False})["enabled"]


def test_only_cli_can_supply_neon_and_only_as_executor(tmp_path, monkeypatch):
    from engine import routes

    rows = routes.providers() + [
        {
            "slug": "other",
            "models": ["google/gemini-4-neon-high", "Neon", "Gemini_4_Neon"],
        },
        {"slug": "Antigravity", "models": ["unverified"]},
    ]
    monkeypatch.setattr(routes, "providers", lambda: rows)
    options = routes.catalog()
    assert not any(k.startswith(("other/", "Antigravity/")) for k in options)
    assert options["neon"]["efforts"] == ["low", "medium", "high", "xhigh"]
    db = tmp_path / "prefs"
    for changes in (
        {"lead": "neon"},
        {"lead": "other/Neon"},
        {"effort": "none"},
        {"effort": "default"},
        {"effort": "max"},
    ):
        with pytest.raises(routes.RouteError):
            routes.update(db, "a", 0, changes, options=options)
    assert routes.read(db, "a")["version"] == 0


def test_matches_without_resolved_pin_checks_effort_and_provider():
    from types import SimpleNamespace

    from engine import native, routes

    provider, model = routes.MODELS["astra"]
    agent = SimpleNamespace(
        provider=provider, model=model, reasoning_config={"effort": "minimal"}
    )
    assert not native.matches(agent, "astra", "minimal")
    agent.provider = "custom"
    agent.requested_provider = provider
    agent.reasoning_config = {"effort": "high"}
    assert not native.matches(agent, "astra", "high")


def test_broken_optional_data_does_not_widen_or_redirect_another_route(monkeypatch):
    from agent import reasoning_effort as runtime

    from engine import routes

    row = {
        "slug": "custom:test",
        "models": ["missing", "narrow", "bad-cap"],
        "capabilities": {"bad-cap": "bad"},
    }
    monkeypatch.setattr(routes, "providers", lambda: [row])
    monkeypatch.setattr(
        runtime,
        "offered_effort_levels",
        lambda p, m, **kw: None if m == "missing" else ("high", "high", "bogus"),
    )
    monkeypatch.setattr(
        runtime, "route_supported_efforts", lambda p, m, **kw: ("high", "bogus")
    )
    options = routes.catalog()
    assert options["custom:test/missing"]["efforts"] == ["high"]
    assert options["custom:test/narrow"]["efforts"] == ["high"]
    assert "custom:test/bad-cap" not in options

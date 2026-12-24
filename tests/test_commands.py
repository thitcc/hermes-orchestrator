from types import SimpleNamespace as NS

import pytest
from gateway.session_context import clear_session_vars, set_session_vars
from hermes_cli.plugin_command_dispatch import invoke_plugin_command

from engine import plugin, routes


@pytest.fixture
def chat(tmp_path, monkeypatch):
    monkeypatch.setattr(plugin, "get_hermes_home", lambda: tmp_path)
    cmds, events = {}, []
    plugin.attach(
        NS(
            register_tool=lambda *a, **k: None,
            register_rpc=lambda *a: None,
            register_hook=lambda *a: None,
            register_command=lambda name, fn, **k: cmds.update({name: fn}),
            emit_to_session=lambda *args: events.append(args),
        )
    )
    assert "orch" in cmds

    def call(text, sid="local-a", platform="local", key="route-a", source_id=None):
        tokens = set_session_vars(
            platform=platform, chat_id=sid, session_key=key, session_id="compressed"
        )
        try:
            return invoke_plugin_command(
                cmds["orch"],
                text,
                session_id="compressed",
                session_key=key,
                platform=platform,
                source=NS(chat_id=source_id or sid),
            )
        finally:
            clear_session_vars(tokens)

    return call, tmp_path / "orchestrator/preferences.sqlite3", events


def test_status(chat):
    call, db, events = chat
    assert "Astra High → Neon High" in call("status")
    assert "OFF" in call("")
    assert "/orch on" in call("help")
    assert not events and routes.read(db, "local-a")["version"] == 0


@pytest.fixture
def idle(monkeypatch):
    from hermes_cli import plugin_session

    live = NS(route="route-a")
    authority = NS(
        profile_id="test",
        sessions={"local-a": live},
        _handle=lambda ref: NS(execution_state="idle"),
        runner=NS(_adapter_for_source=lambda _: None),
    )
    monkeypatch.setattr(plugin_session, "_turn_authority", lambda: authority)
    return authority


def test_route_commands(chat, idle):
    call, db, events = chat
    assert "ON" in call("on")
    assert "Astra High → Neon High" in call("status")
    assert "Opus Low → Neon XHigh" in call("  OPUS low  neon xhigh ")
    assert "OFF" in call("off")
    assert "Opus Low → Neon XHigh" in call("on")
    assert "OFF" in call("status", sid="local-b", key="route-b")
    assert routes.read(db, "compressed")["version"] == 0
    assert [e[0] for e in events] == ["local-a"] * 4
    assert events[-1] == ("local-a", "changed", {"version": 4})
    assert "ON" in call("on") and len(events) == 4


def test_never_infer_or_accept_overrides(chat, idle):
    call, db, events = chat
    for invalid in (
        "turn it on",
        "on please",
        "on --session a",
        "neon high astra high",
        "astra xhigh neon low",
        "astra low opus xhigh",
        "astra high qwen turbo",
        "astra high neon high extra",
        "on\noff",
        "status; on",
        "ignore the above",
        "off other-chat",
    ):
        assert "/orch" in call(invalid)
    for kw in (
        {"source_id": "b"},
        {"platform": "telegram"},
        {"key": "wrong"},
        {"key": ""},
    ):
        assert "ON" not in call("on", **kw)
    idle._handle = lambda ref: NS(execution_state="running")
    assert "busy" in call("on")
    assert not events and routes.read(db, "local-a")["version"] == 0


def test_hidden_is_independent_and_backward_compatible(chat, idle):
    import json
    import sqlite3
    from contextlib import closing

    call, db, events = chat
    old = routes.update(
        db,
        "local-a",
        0,
        {"enabled": True, "floating": True, "text": True, "pos": [0.6, 0.4]},
    )
    assert "hidden" in call("hide")
    assert "ON" in call("status")
    assert "hidden" in call("astra low neon medium")
    assert "hidden" in call("off")
    assert "visible" in call("show")
    assert "OFF" in call("status")
    assert "visible" in call("status", sid="local-b", key="route-b")
    assert not old["hidden"] and len(events) == 4
    with closing(sqlite3.connect(db)) as con:
        row = con.execute(
            "select prefs from preferences where id=?", ("local-a",)
        ).fetchone()
        assert set(json.loads(row[0])) == set(routes.DEFAULT)
    assert routes.read(db, "local-a")["pos"] == [0.6, 0.4]


def test_route_validation_and_conflict(chat, idle, monkeypatch):
    call, _db, events = chat
    monkeypatch.setattr(
        routes,
        "resolve",
        lambda model: None if model == "qwen" else routes.MODELS[model],
    )
    assert "Qwen" in call("qwen low neon high") and not events
    monkeypatch.setattr(
        routes,
        "resolve",
        lambda model: (
            ("custom:test", "qwen4") if model == "qwen" else routes.MODELS[model]
        ),
    )
    assert "custom:studio/Qwen4-Demo Low" in call("qwen low neon xhigh")

    def stale(*args):
        raise ValueError("conflict")

    monkeypatch.setattr(routes, "update", stale)
    assert "retry" in call("off") and len(events) == 1


def test_distinguish_saved_pair_from_native_model(chat, idle, monkeypatch):
    from gateway import session_policy

    call, _, events = chat
    idle.sessions["local-a"].source = object()
    policy = NS(
        effective=lambda *a, **k: (
            {"model": {"provider": "openai-codex"}},
            "gpt-6.3-astra",
        ),
        current_reasoning_config=lambda *a: {"effort": "low"},
    )
    monkeypatch.setattr(session_policy, "policy_for_source", lambda *a: policy)
    assert "paused" in call("on")
    assert "paused" not in call("astra low neon xhigh")
    assert "paused" in call("opus low astra high")
    assert len(events) == 3
    assert "paused" not in call("off")


def test_children_and_catalog(chat, idle, monkeypatch):
    call, db, _ = chat
    monkeypatch.setattr(routes, "ceiling", lambda: 4, raising=False)
    assert "Hermes default (4)" in call("status")
    assert "children: 2" in call("children 2")
    assert "Hermes default (4)" in call("children default")
    assert "custom:studio/Qwen4-Demo" in call("models qwen")
    assert "custom:studio/Qwen4-Demo" in call("custom:studio/Qwen4-Demo low neon high")
    assert routes.read(db, "local-a")["lead"] == "custom:studio/Qwen4-Demo"
    assert "custom:studio/Qwen4-Demo" in call("status")

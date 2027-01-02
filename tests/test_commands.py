import json
import sqlite3
from contextlib import closing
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


def test_multiple_command_and_status_preserve_the_single_default(
    chat, idle, monkeypatch
):
    call, db, events = chat
    monkeypatch.setattr(routes, "ceiling", lambda: 3)
    assert "/orch multiple" in call("help")
    call("children 2")
    call("hide")
    call("opus high neon medium")
    command = "MULTIPLE opus HIGH astra Low custom:studio/Qwen4-Demo NONE"
    reply = call(command)
    assert reply == call("status") == call(command)
    assert "ON" in reply and "Multiple" in reply and "hidden" in reply
    for message in (reply, call("help")):
        assert "can edit" in message.lower() and "usage" in message.lower()
    assert "Opus High" in reply and "Astra Low" in reply and "Neon" not in reply
    assert "custom:studio/Qwen4-Demo Off" in reply and "children: 2" in reply
    for alias in ("astra", "opus"):
        assert "/".join(routes.MODELS[alias]) in reply
    saved = routes.read(db, "local-a")
    assert saved["executor"] == "neon" and saved["effort"] == "medium"
    assert saved["executors"] == [
        {"executor": "astra", "effort": "low"},
        {"executor": "custom:studio/Qwen4-Demo", "effort": "none"},
    ]
    assert "OFF" in call("off") and "Multiple" in call("status")
    assert reply == call("on")
    assert "Single" in call("opus high neon medium")
    single = routes.read(db, "local-a")
    assert single["executors"] == [] and single["hidden"] and single["children"] == 2
    assert len(events) == single["version"] == 7


def test_multiple_status_checks_only_active_routes(chat, idle, monkeypatch):
    call, db, events = chat
    inventory = routes.providers()
    monkeypatch.setattr(routes, "providers", lambda: inventory)
    call("astra high opus medium")
    inventory.pop(1)  # The inactive Single default disappears.
    command = "multiple astra high neon xhigh custom:studio/Qwen4-Demo low"
    ready = call(command)
    assert "Multiple" in ready and "paused" not in ready
    assert "Neon XHigh" in ready and "antigravity/gemini-4-neon" in ready
    inventory.pop()  # The second active executor disappears.
    stale = call("status")
    assert "paused" in stale and "executor 2" in stale and "/orch models" in stale
    assert "Delegation paused" not in stale
    assert "manually" not in stale
    assert "OFF" in call("off")
    assert "No changes" in call("on")
    assert not routes.read(db, "local-a")["enabled"] and len(events) == 3
    assert "ON" in call("multiple astra high neon xhigh astra low")


def test_multiple_accepts_32_long_pins_and_rejects_invalid_changes(
    chat, idle, monkeypatch
):
    call, db, events = chat
    rows = routes.providers()
    names = ["Model-" + "x" * 50 + str(i) for i in range(33)]
    rows.append({"slug": "custom:studio2", "models": names})
    monkeypatch.setattr(routes, "providers", lambda: rows)
    pins = [f"custom:studio2/{name} low" for name in names]
    command = "multiple astra high " + " ".join(pins[:32])
    assert "Multiple (32)" in call(command)
    saved = routes.read(db, "local-a")
    assert len(saved["executors"]) == 32
    for invalid in (
        command + " " + pins[-1],
        "multiple astra high",
        "multiple astra high neon low",
        "multiple astra high neon low opus",
        "multiple neon high astra low opus high",
        "multiple astra high neon high astra none",
        "multiple astra high astra low openai-codex/gpt-6.3-astra high",
        "multiple astra high neon low missing/model high",
        "multiple astra high neon low opus high\noff",
    ):
        assert "No changes" in call(invalid)
    idle._handle = lambda ref: NS(execution_state="running")
    assert "busy" in call("multiple astra high neon high opus low")
    assert len(events) == 1 and routes.read(db, "local-a") == saved


def test_never_infer_or_accept_overrides(chat, idle):
    call, db, events = chat
    for invalid in (
        "turn it on",
        "on please",
        "on --session a",
        "neon high astra high",
        "astra ultra neon low",
        "astra low opus persistent",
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


def test_legacy_qwen_needs_exact_choice_even_with_one_match(chat, idle):
    call, db, events = chat
    call("status")
    with closing(sqlite3.connect(db)) as con, con:
        con.execute(
            "INSERT INTO preferences VALUES(?,?,?)",
            ("local-a", 1, json.dumps(dict(routes.DEFAULT, lead="qwen", enabled=True))),
        )
    for command in ("on", "qwen low neon high"):
        reply = call(command)
        assert "provider/model" in reply and "/orch models qwen" in reply
        assert not events and routes.read(db, "local-a")["version"] == 1
    assert "OFF" in call("off")
    assert "ON" in call("custom:studio/Qwen4-Demo low neon high")
    assert routes.read(db, "local-a")["lead"] == "custom:studio/Qwen4-Demo"
    assert len(events) == 1


def test_qwen_alias_requires_one_match(chat, idle, monkeypatch):
    call, db, events = chat
    data = routes.providers()
    data.append({"slug": "custom:other", "models": ["qwen4"]})
    monkeypatch.setattr(routes, "providers", lambda: data)
    ambiguous = call("qwen low neon high")
    assert "ambiguous" in ambiguous and "provider/model" in ambiguous
    assert not events and routes.read(db, "local-a")["version"] == 0
    data.pop()
    assert "custom:studio/Qwen4-Demo Low" in call("qwen low neon high")
    assert len(events) == 1


def test_unavailable_model_or_effort(chat, idle, monkeypatch):
    call, db, events = chat
    data = [
        {
            "slug": "custom:studio",
            "models": ["Qwen4-Demo"],
            "capabilities": {"Qwen4-Demo": {"reasoning_efforts": ["low"]}},
        },
    ]
    monkeypatch.setattr(routes, "providers", lambda: data)
    for command, issue in (
        ("missing/model low neon high", "model"),
        ("unknown low neon high", "model"),
        ("qwen xhigh neon high", "effort"),
        ("qwen high neon high", "effort"),
        ("qwen low custom:studio/Qwen4-Demo default", "effort"),
    ):
        reply = call(command)
        assert issue in reply and "/orch models" in reply and "No changes" in reply
        assert "Invalid command" not in reply
        assert not events and routes.read(db, "local-a")["version"] == 0
    assert "custom:studio/Qwen4-Demo Low" in call("qwen low neon high")
    assert len(events) == 1


def test_catalog_failure_is_not_a_conflict_and_does_not_block_off(
    chat, idle, monkeypatch
):
    call, db, events = chat
    assert "ON" in call("on")

    def unavailable():
        raise ValueError("internal detail")

    monkeypatch.setattr(routes, "providers", unavailable)
    reply = call("qwen low neon high")
    assert "Catalog unavailable" in reply and "internal detail" not in reply
    assert routes.read(db, "local-a")["version"] == 1
    assert "OFF" in call("off") and len(events) == 2


def test_broken_settings_are_not_a_version_conflict(chat, idle):
    call, db, events = chat
    call("status")
    with closing(sqlite3.connect(db)) as con, con:
        con.execute("INSERT INTO preferences VALUES(?,?,?)", ("local-a", 1, "{}"))
    assert "Settings unavailable" in call("on") and not events


def test_route_conflict(chat, idle):
    call, db, events = chat

    def concurrent_edit(ref):
        routes.update(db, "local-a", 0, {"hidden": True})
        return NS(execution_state="idle")

    idle._handle = concurrent_edit
    reply = call("on")
    assert "retry" in reply and "/orch status" in reply and not events
    saved = routes.read(db, "local-a")
    assert saved["hidden"] and not saved["enabled"]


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
    inventory = routes.providers()
    reads = []

    def providers():
        reads.append(True)
        return inventory

    monkeypatch.setattr(routes, "providers", providers)
    assert "paused" in call("on")
    assert len(reads) == 1
    assert "paused" not in call("astra low neon xhigh")
    assert "paused" in call("opus low astra high")
    assert len(events) == 3
    assert "paused" not in call("off")
    assert len(reads) == 3


def test_children_and_catalog(chat, idle, monkeypatch):
    call, db, _ = chat
    monkeypatch.setattr(routes, "ceiling", lambda: 4, raising=False)
    assert "Hermes default (4)" in call("status")
    assert "children: 2" in call("children 2")
    assert "Hermes default (4)" in call("children default")
    monkeypatch.setattr(routes, "ceiling", lambda: 0)
    assert "children: unavailable" in call("status")
    assert "custom:studio/Qwen4-Demo" in call("models qwen")
    assert "custom:studio/Qwen4-Demo" in call("custom:studio/Qwen4-Demo low neon high")
    assert routes.read(db, "local-a")["lead"] == "custom:studio/Qwen4-Demo"
    assert "custom:studio/Qwen4-Demo" in call("status")


def test_off_and_extended_efforts_in_commands(chat, idle, monkeypatch):
    from gateway import session_policy

    call, db, events = chat
    idle.sessions["local-a"].source = object()
    pin = "custom:studio/Qwen4-Demo"
    policy = NS(
        effective=lambda *a, **k: (
            {"model": {"provider": "custom:studio"}},
            "Qwen4-Demo",
        ),
        current_reasoning_config=lambda *a: {"enabled": False},
    )
    monkeypatch.setattr(session_policy, "policy_for_source", lambda *a: policy)
    assert "none" in call("models qwen")
    result = call(f"{pin} NONE {pin} XHigh")
    assert f"{pin} Off → {pin} XHigh" in result and "paused" not in result
    assert routes.read(db, "local-a")["lead_effort"] == "none"
    mismatch = call("astra xhigh qwen none")
    assert "Astra XHigh" in mismatch and f"Current: {pin} Off" in mismatch
    assert routes.read(db, "local-a")["effort"] == "none"
    for invalid in (
        "astra none neon high",
        "qwen default neon low",
        "astra high neon none",
        "astra high neon max",
    ):
        assert "No changes" in call(invalid)
    assert len(events) == 2 and routes.read(db, "local-a")["version"] == 2


def test_status_pauses_if_saved_effort_is_no_longer_supported(chat, idle, monkeypatch):
    from gateway import session_policy

    call, db, events = chat
    idle.sessions["local-a"].source = object()
    policy = NS(
        effective=lambda *a, **k: (
            {"model": {"provider": "openai-codex"}},
            "gpt-6.3-astra",
        ),
        current_reasoning_config=lambda *a: {"effort": "xhigh"},
    )
    monkeypatch.setattr(session_policy, "policy_for_source", lambda *a: policy)
    rows = routes.providers()
    monkeypatch.setattr(routes, "providers", lambda: rows)
    assert "paused" not in call("astra xhigh neon high")
    rows[0]["capabilities"] = {"gpt-6.3-astra": {"reasoning_efforts": ["low"]}}
    assert "paused" in call("status")
    assert "paused" in call("on")
    assert len(events) == 1 and routes.read(db, "local-a")["lead_effort"] == "xhigh"


def test_status_flags_stale_executor_without_suggesting_a_leader_change(
    chat, idle, monkeypatch
):
    call, db, events = chat
    rows = routes.providers()
    monkeypatch.setattr(routes, "providers", lambda: rows)
    assert "ON" in call("astra high qwen xhigh")
    rows[-1]["capabilities"] = {"Qwen4-Demo": {"reasoning": False}}
    reply = call("status")
    assert "paused" in reply and "executor" in reply and "/orch models" in reply
    assert "manually" not in reply
    assert len(events) == 1 and routes.read(db, "local-a")["effort"] == "xhigh"


def test_jobs_shows_observed_outcomes(chat, monkeypatch):
    call, _, _ = chat
    s = {
        "total": 6,
        "limit": 4,
        "peak": 3,
        "queued_initial": 3,
        "queued": 0,
        "running": 0,
        "stopping": 1,
        "stop_requested": True,
        "elapsed_ms": 32001,
        "counts": {
            "completed": 1,
            "warning": 1,
            "failed": 1,
            "cancelled": 1,
            "interrupted": 1,
        },
    }
    rows = [
        {"job_id": "a", "state": "stopping", "completed": 5, "total": 6, "summary": s},
        {"job_id": "b", "state": "uncertain", "availability": "uncertain"},
        {"job_id": "c", "state": "complete", "availability": "receipt"},
    ]
    monkeypatch.setattr(plugin.Supervisor, "recent", lambda self, sid: rows)
    a, b, c = call("jobs").splitlines()
    assert a.startswith("a · stopping · 5/6")
    for part in (
        "1 succeeded",
        "1 warning",
        "1 failed",
        "1 cancelled",
        "1 interrupted",
        "1 stopping",
        "32.0s",
        "peak 3/4",
        "3 initially queued",
        "stop requested",
    ):
        assert part in a
    assert "outcome unknown" in b and "receipt only" in c and "0/0" not in b + c

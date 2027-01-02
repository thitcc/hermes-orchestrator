"""Lightweight local authority fixture adapted from Hermes tests/gateway/test_surface_admission.py and test_session_plugin_rpc.py."""

import asyncio
import json
import shutil
from pathlib import Path
from types import SimpleNamespace

from gateway.session_context import clear_session_vars, set_session_vars
from tools.registry import registry


def test_plugin_rpc(tmp_path, monkeypatch):
    from gateway import run_api
    from gateway.config import GatewayConfig, Platform
    from gateway.owner_identity import principal_subject
    from gateway.session import SessionSource, SessionStore, build_session_key
    from gateway.session_authority import LiveSession, initialize_session_authority
    from gateway.session_controls import AuthorityConnection
    from hermes_cli import plugins
    from persistence.conversation.sessions import NewSession

    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    store = SessionStore(tmp_path / "sessions", GatewayConfig())

    async def no_model(*a, **k):
        raise AssertionError("No provider calls")

    runner = SimpleNamespace(
        _session_db=store.persistence,
        session_store=store,
        _draining=False,
        _handle_message=no_model,
        _adapter_for_source=lambda s: None,
    )

    async def run():
        auth = await initialize_session_authority(
            runner, profile_id=str(tmp_path), instance_id="owner"
        )
        package = Path(__file__).resolve().parents[1]
        f = tmp_path / "plugins" / "hermes-orchestrator"
        f.mkdir(parents=True)
        for name in ("__init__.py", "plugin.yaml"):
            shutil.copy(package / name, f / name)
        shutil.copytree(package / "engine", f / "engine")
        (tmp_path / "config.yaml").write_text(
            "plugins:\n  enabled: [hermes-orchestrator]\n"
        )
        mgr = plugins.PluginManager()
        monkeypatch.setattr(plugins, "_plugin_manager", mgr)
        A, B, C = ["local-" + i * 64 for i in "abc"]
        (tmp_path.parent / (tmp_path.name + "-workspace")).mkdir()
        for sid in (A, B, C):
            source = SessionSource(
                platform=Platform.LOCAL,
                chat_id=sid,
                user_id=principal_subject(
                    {"user_id": "other" if sid == C else "owner"}
                ),
            )
            auth.persistence.sessions.create(NewSession(session_id=sid, source="local"))
            auth.sessions[sid] = LiveSession(source, sid)
        monkeypatch.setattr(run_api, "_ACTIVE_RUNNER", runner)
        first, second, other = [], [], []
        for sid, frames in ((A, first), (A, second), (B, other)):
            auth.sessions[sid].event_stream.observers.add(frames.append)

        def updates(frames):
            return [
                (frame["params"]["session_id"], frame["params"]["payload"])
                for frame in frames
                if frame["params"]["type"] == "plugin.hermes-orchestrator.changed"
            ]

        owner = AuthorityConnection(auth, object(), {"user_id": "owner"})
        reader = AuthorityConnection(
            auth, object(), {"user_id": "owner", "capabilities": ["session:read"]}
        )

        submitter = AuthorityConnection(
            auth,
            object(),
            {"user_id": "owner", "capabilities": ["session:read", "session:submit"]},
        )

        async def select(client, sid, method="settings", **args):
            reply = await client.dispatch(
                {
                    "id": 1,
                    "method": "plugin.hermes-orchestrator." + method,
                    "params": {"session_id": sid, **args},
                }
            )
            return reply.get("result", reply.get("error"))

        try:
            initial = await select(owner, A)
            assert initial["enabled"] is False and initial.get("summary_version") == 1
            assert initial.get("multiple_version") == 2
            assert await select(owner, A, "retention") == {
                "save": False,
                "has_saved": False,
            }
            assert (await select(owner, B, "retention", save=True))["save"]
            assert (await select(owner, A, "retention"))["save"]
            for bad in (
                {"owner": B},
                {"save": 1},
                {"clear": 1},
                {"clear": True, "save": False},
                {"user_id": "owner"},
            ):
                assert "error" in await select(owner, A, "retention", **bad)
            assert (await select(owner, A, "retention", clear=True))["save"]
            assert not (await select(owner, B, "retention", save=False))["save"]
            assert (await select(owner, A)) == initial
            assert await select(owner, A, "activity", history=True) == {"jobs": []}
            assert "error" in await select(owner, A, "activity", history=1)
            assert await select(owner, A, "activity") == {"jobs": []}
            for who, sid in ((reader, A), (submitter, A), (owner, C)):
                for params in ({}, {"save": True}, {"clear": True}):
                    denied = await select(who, sid, "retention", **params)
                    assert denied["data"]["reason"] == "permission_denied"
                denied = await select(
                    who, sid, "activity", action="stop", job_id="x", index=0
                )
                assert denied["data"]["reason"] == "permission_denied"
            assert "error" in await select(owner, None, "activity")
            assert "error" in await select(owner, A, "activity", session_key=B)
            # Exercise actual discovery, not a mock of either host entry point.
            (entry,) = (
                p for p in mgr.list_plugins() if p["name"] == "hermes-orchestrator"
            )
            assert entry["enabled"] and not entry["error"]
            assert (entry["commands"], entry["tools"], entry["hooks"]) == (1, 2, 3)
            assert callable(plugins.get_plugin_command_handler("orch"))
            catalog = await select(owner, A, catalog=True)
            # The Desktop must not switch to an inferred endpoint before saving.
            assert "custom:studio/Qwen4-Demo" in catalog["models"]
            assert "qwen" not in catalog["aliases"]
            saved = await select(owner, A, version=0, changes={"enabled": True})
            assert saved["executor"] == "neon" and saved["multiple_version"] == 2
            assert (
                await select(
                    owner, B, version=0, changes={"enabled": True, "executor": "astra"}
                )
            )["version"] == 1
            assert (await select(reader, A))["data"]["reason"] == "permission_denied"
            assert (await select(owner, C))["data"]["reason"] == "permission_denied"
            for method, params in (
                ("slash.exec", {"command": "/orch off"}),
                ("command.dispatch", {"name": "orch", "arg": "off"}),
            ):
                for client, sid in ((reader, A), (submitter, A), (owner, C)):
                    reply = await client.dispatch(
                        {
                            "id": 2,
                            "method": method,
                            "params": {"session_id": sid, **params},
                        }
                    )
                    assert reply["error"]["data"]["reason"] == "permission_denied", (
                        reply
                    )
            assert (await select(owner, A))["enabled"] is True
            assert "error" in await select(owner, None)
            assert "error" in await select(owner, A, session_key=B)
            assert "error" in await select(
                owner, A, version=1, changes={"lead": "neon"}
            )
            assert "error" in await select(
                owner, A, version=0, changes={"lead": "opus"}
            )
            # Only successful writes invalidate attached viewers, never reads,
            # stale edits or activity in a different conversation.
            assert updates(first) == updates(second) == [(A, {"version": 1})]
            assert updates(other) == [(B, {"version": 1})]
            for sid, agent in [(B, "astra"), (A, "neon")]:
                key = build_session_key(auth.sessions[sid].source)
                toks = set_session_vars(
                    platform="local",
                    chat_id=sid,
                    session_key=key,
                    session_id=sid + "-compressed",
                    ui_session_id="new-ui",
                    cwd=str(tmp_path.parent / (tmp_path.name + "-workspace")),
                )
                try:
                    data = json.loads(
                        registry.dispatch("orch_status", {}, scope=mgr.scope_key)
                    )
                    assert data.get("executor") == agent, data
                    denied = json.loads(
                        registry.dispatch(
                            "orch_execute",
                            {"goal": "test", "session_id": C},
                            scope=mgr.scope_key,
                        )
                    )
                    assert "error" in denied
                    if sid == A:
                        # Local root + real registry + adapter; deliberately empty CLI search path.
                        with monkeypatch.context() as clean:
                            clean.setenv(
                                "PATH",
                                str(tmp_path.parent / (tmp_path.name + "-workspace")),
                            )
                            clean.setenv("TERMINAL_ENV", "local")
                            parent = SimpleNamespace(
                                provider="openai-codex",
                                model="gpt-6.3-astra",
                                reasoning_config={"effort": "high"},
                                _delegate_depth=0,
                                _current_turn_token="fixture-turn",
                            )
                            result = json.loads(
                                registry.dispatch(
                                    "orch_execute",
                                    {"goal": "check local CLI availability"},
                                    parent_agent=parent,
                                    scope=mgr.scope_key,
                                )
                            )
                            assert result.get("code") == "cli_missing", result
                            for flag in (True, False, "yes", 1, None):
                                result = json.loads(
                                    registry.dispatch(
                                        "orch_execute",
                                        {"goal": "review", "read_only": flag},
                                        parent_agent=parent,
                                        scope=mgr.scope_key,
                                    )
                                )
                                if type(flag) is bool:
                                    assert result.get("code") == "cli_missing", result
                                else:
                                    assert "error" in result and "code" not in result
                finally:
                    clear_session_vars(toks)
        finally:
            await owner.close()
            await reader.close()
            await submitter.close()
            mgr.unload("hermes-orchestrator")

    asyncio.run(run())

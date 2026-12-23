"""Only a registered, gateway-bound slash command can change these settings by text."""

import sqlite3
from contextlib import suppress

from gateway.session_context import bound_session_key

from . import routes

HELP = """/orch status · /orch on · /orch off
/orch <lead> <effort> <executor> <effort> — select and enable
/orch astra high neon high
/orch hide · /orch show — Desktop control only
Models: astra, opus, qwen; neon as executor only.
Effort: low, medium, high; xhigh for neon only.
Choose the matching chat model and effort in Hermes."""


def leader_matches(sid, value):
    # A slash handler has no client capability for session.model. Never
    # impersonate the user or replace the profile model. This is advisory;
    # native.matches checks the actual agent again before each delegation.
    from types import SimpleNamespace

    from gateway.session_policy import policy_for_source
    from hermes_cli.plugin_session import _turn_authority

    from .native import matches

    authority = _turn_authority()
    live = authority.sessions[sid]
    if live.route != bound_session_key():
        return None
    policy = policy_for_source(authority.runner, live.source)
    config, model = policy.effective(authority, secrets=False)
    return matches(
        SimpleNamespace(
            model=model,
            provider=config["model"]["provider"],
            reasoning_config=policy.current_reasoning_config(
                authority.runner, live.route
            ),
        ),
        value["lead"],
        value["lead_effort"],
    )


def describe(sid, value):
    pair = " → ".join(
        f"{value[m].title()} {value[e].title() if value[e] != 'xhigh' else 'XHigh'}"
        for m, e in (("lead", "lead_effort"), ("executor", "effort"))
    )
    note = ""
    if value["enabled"]:
        matched = None
        with suppress(Exception):
            matched = leader_matches(sid, value)
        if not matched:
            why = "Delegation paused" if matched is False else "Leader unverified"
            note = f"\n{why}. Select {value['lead'].title()} {value['lead_effort'].title()} in Hermes for this chat."
    return f"Orchestrator {'ON' if value['enabled'] else 'OFF'} · {pair} · Desktop {'hidden' if value['hidden'] else 'visible'}{note}"


def parse(raw):
    if (
        not isinstance(raw, str)
        or not raw.isascii()
        or len(raw) > 100
        or "\n" in raw
        or "\r" in raw
    ):
        raise ValueError
    match raw.lower().split():
        case [] | ["status"]:
            return {}
        case ["hide"]:
            return {"hidden": True}
        case ["show"]:
            return {"hidden": False}
        case ["on"]:
            return {"enabled": True}
        case ["off"]:
            return {"enabled": False}
        case [lead, lead_effort, executor, effort]:
            changes = {
                "enabled": True,
                "lead": lead,
                "lead_effort": lead_effort,
                "executor": executor,
                "effort": effort,
            }
            routes.validate(routes.DEFAULT | changes)
            return changes
        case _:
            raise ValueError


def idle_chat(sid, key):
    # The gateway also dispatches plugin commands during a turn. Check the
    # same profile-scoped authority and execution state as session_commands.
    from gateway.session_contract import SessionRef
    from hermes_cli.plugin_session import _turn_authority

    authority = _turn_authority()
    live = authority.sessions.get(sid) if authority else None
    return (
        live is not None
        and live.route == key
        and authority._handle(SessionRef(authority.profile_id, sid)).execution_state
        == "idle"
    )


def register(ctx, db, current):
    def orch(raw, *, source=None, session_key=None, platform=None):
        sid = current()
        if (
            not sid
            or platform != "local"
            or session_key != bound_session_key()
            or getattr(source, "chat_id", None) != sid
        ):
            return "A bound local Hermes chat is required."
        if isinstance(raw, str) and raw.strip().lower() == "help":
            return HELP
        try:
            changes = parse(raw)
        except ValueError:
            return "Invalid command. No changes.\n" + HELP
        try:
            before = routes.read(db, sid)
            if not changes or all(before[k] == v for k, v in changes.items()):
                return describe(sid, before)
            if changes.get("enabled"):
                pair = before | changes
                if not all(routes.resolve(pair[key]) for key in ("lead", "executor")):
                    return "Configure exactly one Qwen 4 route first. No changes."
            if not idle_chat(sid, session_key):
                return "Chat busy or unavailable. Retry /orch when idle."
            saved = routes.update(db, sid, before["version"], changes)
        except ValueError:
            return "Settings changed. Check /orch status and retry."
        except (OSError, sqlite3.Error):
            return "Settings unavailable. Check /orch status."
        except (LookupError, RuntimeError, ImportError, AttributeError, TypeError):
            return "Cannot verify this chat. Check /orch status."
        # A disconnected viewer does not undo the committed change.
        with suppress(Exception):
            ctx.emit_to_session(sid, "changed", {"version": saved["version"]})
        return describe(sid, saved)

    ctx.register_command(
        "orch",
        orch,
        description="Control orchestration for this chat",
        args_hint="[status|on|off|hide|show|help|lead effort executor effort]",
        argument_mode="text",
    )

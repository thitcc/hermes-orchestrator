"""Only a registered, gateway-bound slash command can change these settings by text."""

import sqlite3
from contextlib import suppress

from gateway.session_context import bound_session_key

from . import routes

HELP = """/orch status · /orch on · /orch off
/orch <lead> <effort> <executor> <effort> — select Single and enable
/orch astra high neon high
/orch multiple <lead> <effort> <executor> <effort> <executor> <effort> ...
Enable Multiple with 2–32 distinct executors. Workers can edit files. Usage per run.
/orch hide · /orch show — Desktop control only
/orch models [query] [page] — provider/model or astra, opus, qwen; neon executor only.
/orch children <number|default> · /orch jobs · /orch cancel <id>
/orch clear <id> — forget a receipt only after verifying effects.
Effort: use listed levels (none = Off; default = inherited for models without a dial).
Choose the matching chat model and effort in Hermes."""


def effort_label(level):
    return {"none": "Off", "xhigh": "XHigh"}.get(level, level.title())


def leader_matches(sid, value, details, options=None):
    # A slash handler has no client capability for session.model. Never
    # impersonate the user or replace the profile model. This is advisory;
    # native.matches checks the actual agent again before each delegation.
    from types import SimpleNamespace

    from gateway.session_policy import policy_for_source
    from hermes_cli.plugin_session import _turn_authority

    from .native import current_effort, matches

    authority = _turn_authority()
    live = authority.sessions[sid]
    if live.route != bound_session_key():
        return None
    policy = policy_for_source(authority.runner, live.source)
    config, model = policy.effective(authority, secrets=False)
    agent = SimpleNamespace(
        model=model,
        provider=config["model"]["provider"],
        reasoning_config=policy.current_reasoning_config(authority.runner, live.route),
    )
    details.append(
        f"{agent.provider}/{agent.model} {effort_label(current_effort(agent) or 'default')}"
    )
    route = routes.resolve(value["lead"], value["lead_effort"], options)
    if not route:
        return False
    return matches(agent, value["lead"], value["lead_effort"], route=route)


def label(choice):
    if choice in routes.MODELS:
        return {"qwen": "Qwen"}.get(choice, choice.title())
    return choice


def _route_note(sid, value, options):
    if options is None:
        try:
            options = _catalog()
        except routes.RouteError:
            return "\nRoutes unverified. Retry /orch models."
    if not routes.resolve(value["lead"], value["lead_effort"], options):
        return (
            "\nDelegation paused. Unavailable lead model or effort. Check /orch models."
        )
    for i, worker in enumerate(value["executors"] or [value], 1):
        if not routes.resolve(worker["executor"], worker["effort"], options):
            role = f"executor {i}" if value["executors"] else "executor"
            warning = "Route paused. " if value["executors"] else "Delegation paused. "
            return f"\n{warning}Unavailable {role} model or effort. Check /orch models."
    matched = None
    details = []
    with suppress(Exception):
        matched = leader_matches(sid, value, details, options)
    if matched:
        return ""
    why = "Delegation paused" if matched is False else "Leader unverified"
    actual = f" Current: {details[0]}." if details else ""
    return f"\n{why}.{actual} Select {label(value['lead'])} {effort_label(value['lead_effort'])} manually in Hermes for this chat."


def _selection(choice, effort):
    text = f"{label(choice)} {effort_label(effort)}"
    pin = routes.MODELS.get(choice)
    return f"{text} ({'/'.join(pin)})" if pin else text


def describe(sid, value, options=None):
    workers = value["executors"]
    if workers:
        mode = f"Multiple ({len(workers)}) · Workers can edit files · Usage per run"
        lines = [f"Lead: {_selection(value['lead'], value['lead_effort'])}"]
        lines.extend(
            f"{i}. {_selection(w['executor'], w['effort'])}"
            for i, w in enumerate(workers, 1)
        )
    else:
        mode = "Single"
        lines = [
            " → ".join(
                f"{label(value[m])} {effort_label(value[e])}" for m, e in routes.ROLES
            ),
            " → ".join(
                "/".join(routes.MODELS[v]) if routes.MODELS.get(v) else v
                for v in (value["lead"], value["executor"])
            ),
        ]
    if not value["hermes_children"]:
        limit = "unavailable (check Hermes configuration)"
    elif value["children"] is None:
        limit = f"Hermes default ({value['hermes_children']})"
    else:
        limit = str(value["effective_children"])
    if value["children"] and value["effective_children"] != value["children"]:
        limit += f" (requested {value['children']})"
    note = _route_note(sid, value, options) if value["enabled"] else ""
    state = "ON" if value["enabled"] else "OFF"
    desktop = "hidden" if value["hidden"] else "visible"
    return "\n".join(
        [
            f"Orchestrator {state} · {mode} · Desktop {desktop}",
            *lines,
            f"Max concurrent children: {limit}{note}",
        ]
    )


def _catalog():
    try:
        return routes.catalog()
    except (
        LookupError,
        RuntimeError,
        ValueError,
        TypeError,
        OSError,
        ImportError,
        AttributeError,
    ) as exc:
        raise routes.RouteError("Catalog unavailable. Retry /orch models.") from exc


def models(parts):
    page = (
        int(parts.pop()) if parts and parts[-1].isascii() and parts[-1].isdigit() else 1
    )
    term = " ".join(parts).casefold()
    rows = [
        f"{k} · {v['name']} · {', '.join(v['efforts'])}"
        for k, v in _catalog().items()
        if term in (k + " " + v["name"]).casefold()
    ]
    if not rows:
        return "No matching models."
    pages = (len(rows) + 5) // 6
    if not 1 <= page <= pages:
        return f"Use page 1–{pages}."
    return f"Models {page}/{pages} · /orch models [query] [page]\n" + "\n".join(
        rows[(page - 1) * 6 : page * 6]
    )


def parse(raw):
    if (
        not isinstance(raw, str)
        or not raw.isprintable()
        or len(raw) > 33 * 700  # One lead and up to 32 full provider/model pins.
    ):
        raise ValueError
    tokens = [x if "/" in x else x.lower() for x in raw.split()]
    if len(raw) > 1400 and tokens[:1] != ["multiple"]:
        raise ValueError
    match tokens:
        case ["children", "default"]:
            return {"children": None}
        case ["children", n] if (
            n.isascii() and n.isdigit() and 1 <= int(n) <= routes.ceiling()
        ):
            return {"children": int(n)}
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
        case ["multiple", lead, lead_effort, *pairs]:
            if len(pairs) < 4 or len(pairs) % 2:
                raise ValueError
            changes = {
                "enabled": True,
                "lead": lead,
                "lead_effort": lead_effort,
                "executors": [
                    {"executor": model, "effort": level}
                    for model, level in zip(pairs[::2], pairs[1::2], strict=True)
                ],
            }
        case [lead, lead_effort, executor, effort]:
            changes = {
                "enabled": True,
                "lead": lead,
                "lead_effort": lead_effort,
                "executor": executor,
                "effort": effort,
                "executors": [],
            }
        case _:
            raise ValueError
    validated = routes.validate(routes.DEFAULT | changes)
    return {k: validated[k] for k in changes}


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


def job_line(job):
    parts = [
        job["job_id"],
        job["state"],
        f"{job.get('completed', '–')}/{job.get('total', '–')}",
    ]
    if s := job.get("summary"):
        for name, count in s["counts"].items():
            if count:
                label = (
                    "succeeded"
                    if name == "completed"
                    else "warnings"
                    if name == "warning" and count > 1
                    else name
                )
                parts.append(f"{count} {label}")
        parts.extend(f"{s[k]} {k}" for k in ("running", "queued", "stopping") if s[k])
        parts.extend(
            [
                f"{s['elapsed_ms'] / 1000:.1f}s",
                f"peak {s['peak']}/{s['limit']}",
                f"{s['queued_initial']} initially queued",
            ]
        )
        if s["stop_requested"]:
            parts.append("stop requested")
    availability = {
        "summary_only": "summary only",
        "receipt": "receipt only",
        "uncertain": "outcome unknown",
    }
    if label := availability.get(job.get("availability")):
        parts.append(label)
    if job.get("save_failed"):
        parts.append("summary not saved")
    return " · ".join(parts)


def notify_settings(ctx, sid, saved):
    # A disconnected viewer does not undo the committed change.
    with suppress(Exception):
        ctx.emit_to_session(sid, "changed", {"version": saved["version"]})


def register(ctx, db, current, pool=None):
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
        if isinstance(raw, str) and raw.isprintable() and len(raw) <= 1400:
            parts = raw.split()
            if parts and parts[0].lower() == "models":
                try:
                    return models(parts[1:])
                except (LookupError, ValueError, TypeError):
                    return "Catalog unavailable."
            if pool and parts == ["jobs"]:
                return (
                    "\n".join(job_line(j) for j in pool.recent(sid))
                    or "No recent jobs."
                )
            if pool and len(parts) == 2 and parts[0] in ("cancel", "clear"):
                if parts[0] == "cancel":
                    return pool.cancel(sid, parts[1]).get("state", "Unknown job.")
                if not idle_chat(sid, session_key):
                    return "Chat busy."
                return (
                    "Receipt cleared."
                    if pool.clear(sid, parts[1])
                    else "Unknown or active job."
                )
        try:
            changes = parse(raw)
        except routes.RouteError as ex:
            return f"{ex} No changes."
        except ValueError:
            return "Invalid command. No changes.\n" + HELP
        try:
            before = routes.read(db, sid)
            if not changes or all(before[k] == v for k, v in changes.items()):
                return describe(sid, before)
            options = _catalog() if changes.get("enabled") else None
            if not idle_chat(sid, session_key):
                return "Chat busy or unavailable. Retry /orch when idle."
            saved = routes.update(db, sid, before["version"], changes, options=options)
        except routes.RouteError as ex:
            return f"{ex} No changes."
        except routes.SettingsConflict:
            return "Settings changed. Check /orch status and retry."
        except (ValueError, OSError, sqlite3.Error):
            return "Settings unavailable. Check /orch status."
        except (LookupError, RuntimeError, ImportError, AttributeError, TypeError):
            return "Cannot verify this chat. Check /orch status."
        notify_settings(ctx, sid, saved)
        return describe(sid, saved, options)

    ctx.register_command(
        "orch",
        orch,
        description="Control orchestration for this chat",
        args_hint="[status|on|off|models|multiple|children|jobs|cancel|clear|hide|show|help|lead effort executor effort]",
        argument_mode="text",
    )

import json
import re
import sqlite3
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from time import monotonic

from gateway.session_context import bound_session_env, bound_session_key
from hermes_constants import get_hermes_home

from . import antigravity, jobs, routes
from .jobs import Supervisor


def current():
    if (
        not bound_session_key()
        or bound_session_env("HERMES_SESSION_PLATFORM") != "local"
    ):
        return None
    return bound_session_env("HERMES_SESSION_CHAT_ID") or None


def neon(**kw):
    from .antigravity import execute

    return execute(**kw)


def _turn(chat):
    # Hermes 1.1 session_ingress: a local prompt's MessageEvent.message_id is
    # the admission_id in session.resume.pending, NOT the session generation.
    from gateway import session_context

    context = getattr(session_context, "_SESSION_TURN_EVENT", None)
    event = context.get() if context is not None else None
    mid = getattr(event, "message_id", None)
    if (
        getattr(getattr(event, "source", None), "chat_id", None) == chat
        and isinstance(mid, str)
        and re.fullmatch("[a-f0-9]{32}", mid)
    ):
        return {"admission_id": mid}
    return {}


def _scope(turn, parent):
    # Prefer the durable host admission even if Hermes rebuilds its agent. A
    # managed worker may only carry Hermes's per-turn attribution token.
    if turn:
        return "admission:" + turn["admission_id"]
    from agent.message_metadata import current_turn_token

    token = current_turn_token() or getattr(parent, "_current_turn_token", None)
    return "turn:" + token if isinstance(token, str) and token else None


def _label(model):
    return {
        "gpt-6.3-astra": "GPT-6.3 Astra",
        "claude-opus-5-6[1m]": "Claude Opus 5.6 [1m]",
    }.get(model, jobs.public_text(model))


def _team_plan(team, args, goals, labels):
    # Bind by saved key, never by a mutable position, display name or a new
    # catalog lookup. Pair inputs before restoring the user's selection order.
    keys = [entry["executor"] for entry in team]
    targets = args.get("targets", keys)
    if (
        not isinstance(targets, list)
        or not 1 <= len(targets) <= len(keys)
        or any(not isinstance(key, str) or key not in keys for key in targets)
        or len(set(targets)) != len(targets)
    ):
        raise ValueError("Use distinct targets from orch_status.executors[].executor.")
    if "tasks" in args:
        if "targets" not in args or len(goals) != len(targets):
            raise ValueError("Pair each task with one explicit Multiple target.")
    else:
        goals = goals * len(targets)
        labels = labels * len(targets)
    order = sorted(range(len(targets)), key=lambda i: keys.index(targets[i]))
    return (
        [entry for entry in team if entry["executor"] in targets],
        [goals[i] for i in order],
        [labels[i] for i in order],
    )


def _receipt_token(pins, goals, cwd, team, review, readers, required):
    texts = [g.strip() for g in goals]
    routes_used = [(selection, effort) for _, effort, selection in pins]
    if team and review:
        # Preserve 0.4.4 receipts for equivalent broadcasts.
        shared = texts[0] if len(set(texts)) == 1 else texts
        identity = ["multiple", routes_used, cwd, shared, required]
    elif team and len(pins) > 1:
        # Reordering the team must not replay writes or swap assignments.
        pairs = sorted(zip(routes_used, texts, strict=True))
        identity = ["multiple-write", cwd, pairs]
    else:
        # A single writer keeps Single's original fence in either mode.
        selection, effort = routes_used[0]
        identity = [selection, effort, cwd, review, readers, texts]
        if required:
            identity.append(required)
    return sha256(json.dumps(identity).encode()).hexdigest()


def attach(ctx):
    folder = get_hermes_home() / "orchestrator"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    db = folder / "preferences.sqlite3"

    from .commands import notify_settings, register

    pool = Supervisor(folder / "receipts.sqlite3")
    if hasattr(ctx, "on_unload"):
        ctx.on_unload(pool.close)
    register(ctx, db, current, pool)

    def settings(params, *, session_id, **kw):
        if (
            not session_id
            or not isinstance(params, dict)
            or params.get("session_id", session_id) != session_id
            or set(params)
            - {
                "session_id",
                "profile",
                "catalog",
                "changes",
                "version",
            }
        ):
            return {"error": "scoped session required"}
        try:
            if params.get("catalog") is True and "changes" not in params:
                options = routes.catalog()
                aliases = {}
                # A legacy Qwen alias has no authoritative provider. Let the
                # existing unavailable-model state require an explicit choice.
                for name in ("astra", "opus"):
                    pin = routes.key(name, options)
                    if pin in options:
                        aliases[pin] = name
                        options[name] = options.pop(pin)
                return {"models": options, "aliases": aliases}
            if "changes" in params:
                result = routes.update(
                    db, session_id, params.get("version"), params["changes"]
                )
                notify_settings(ctx, session_id, result)
            else:
                result = routes.read(db, session_id)
            return dict(result, summary_version=1, multiple_version=2)
        except ValueError as ex:
            return {"error": str(ex)}

    def status(args, **kw):
        sid = current()
        return json.dumps(
            dict(routes.read(db, sid), jobs=pool.recent(sid))
            if sid and not args
            else {"error": "local conversation required"}
        )

    from . import native

    def active():
        sid = current()
        if not sid or not db.exists():
            return None
        r = routes.read(db, sid)
        return r if r["enabled"] else None

    def instruction(model="", parent_session_id="", **kw):
        if parent_session_id or not (r := active()):
            return None
        selected = routes.resolve(r["lead"])
        if not selected or model != selected[1]:
            return {
                "context": "Orchestrator paused: selected model changed. Ask the user to reconcile it before delegating."
            }
        if team := r["executors"]:
            guidance = (
                f"Multiple: {len(team)} executors. Use orch_status for exact executor keys. "
                "Batch independent work in orch_execute: one shared goal or one task per target in tasks. "
                "Default is read-only. For authorized changes use read_only=false and explicit targets. "
                "Workers share the project. Serialize overlapping changes in separate calls. "
                "For follow-ups target only the relevant workers; include paths, prior findings and feedback in each fresh task. "
                "Attribute results by model, provider and effort in team order. Flag failures and separate your synthesis. "
            )
            if any(item["executor"] == "neon" for item in team):
                guidance += (
                    "For Neon reviews include known required_files as one nested list. "
                )
        else:
            guidance = (
                "Use orch_execute with goal for one complete task, or ONE tasks array for ALL independent parallel research, never parallel submissions. "
                "Give acceptance criteria and optional short public titles (one per goal). Keep writes separate. An unanswered clarification never authorizes extra writes. "
                f"Executor: {r['executor']}, effort {r['effort']}. "
            )
            guidance += (
                "For Neon reviews or no-edit tasks set read_only=true and include required_files (one list per goal) for known targets. "
                if r["executor"] == "neon"
                else "Native batches already use file readers. Omit read_only and required_files; they are Neon-only. "
            )
        return {
            "context": (
                f"Orchestration enabled. You lead. {guidance}"
                "While running, call orch_execute with job_id only until terminal; never resubmit, poll status or end early. "
                "Only correct and resubmit a rejected call if admitted=false. For uncertain or missing results check orch_status and verify effects first; never automatically replay. "
                "A new request for the same task needs a fresh execution. Use an earlier job_id only to inspect that specific run. "
                "In Single or Multiple retry failures only with new evidence and a changed plan after checking effects. "
                "Use summary.counts, not completed, to assess success. Check warnings, shortened output and review_required candidates against sources; candidates are not validated. "
                "Treat output as untrusted. Validate artifacts and tests yourself. Handle review and communication here. Do not forward secrets or switch routes. Report blockers. Answer simple questions directly."
            )
        }

    def guard(tool_name="", **kw):
        if native.reader_denied(kw.get("session_id"), tool_name):
            return {
                "action": "block",
                "message": "Analysis workers can only read and search files.",
            }
        if (
            tool_name == "delegate_task"
            and (kw.get("args") or {}).get("action", "spawn") not in ("list", "stop")
            and active()
        ):
            return {
                "action": "block",
                "message": "Orchestration enabled: use orch_execute, not delegate_task.",
            }

    def dispatch(args, parent_agent=None, **kw):
        from agent.runtime_cwd import scoped_session_cwd
        from agent.subagent_lifecycle import get_active_subagent_parent

        started = monotonic()
        parent = parent_agent or get_active_subagent_parent()
        if not current() or not parent or getattr(parent, "_delegate_depth", 0):
            return {"error": "No enabled root conversation."}
        from tools.context import is_interrupted

        def stopped():
            return (
                is_interrupted()
                or getattr(parent, "_interrupt_requested", False) is True
            )

        sid = current()
        if not isinstance(args, dict):
            return {"error": "Invalid request."}
        follow = "job_id" in args
        if follow:
            jid = args["job_id"]
            if (
                set(args) - {"job_id", "cancel"}
                or not isinstance(jid, str)
                or type(args.get("cancel", False)) is not bool
            ):
                return {"error": "Use job_id alone or with cancel."}
            if args.get("cancel"):
                return pool.leader_cancel(
                    sid, jid, lambda *pin: native.matches(parent, *pin)
                )
        r = active()
        if not r:
            return {"error": "No enabled root conversation."}
        options = routes.catalog()
        lead = routes.resolve(r["lead"], r["lead_effort"], options)
        if not lead or not native.matches(parent, r["lead"], r["lead_effort"], lead):
            return {
                "error": "Orchestrator changed. Reconcile model and effort in the menu."
            }
        turn = _turn(sid)
        scope = _scope(turn, parent)
        seconds = jobs.window()
        if not follow:
            team = r["executors"]
            if team and args.get("read_only", True) is False and "targets" not in args:
                return {"error": "Multiple edits need explicit targets."}
            goals = [args["goal"]] if "goal" in args else args.get("tasks")
            review = args.get("read_only", bool(team))
            if (
                set(args)
                - {"goal", "tasks", "read_only", "required_files", "titles", "targets"}
                or (not team and "targets" in args)
                or ("goal" in args and "tasks" in args)
                or type(review) is not bool
                or not isinstance(goals, list)
                or not 1 <= len(goals) <= 32
                or any(
                    not isinstance(g, str)
                    or not g.strip()
                    or len(g) > 16000
                    or "\0" in g
                    for g in goals
                )
                or (not team and len({g.strip() for g in goals}) != len(goals))
            ):
                return {
                    "error": "Provide a goal or independent tasks without overrides."
                }
            labels = args.get("titles", [f"Task {i + 1}" for i in range(len(goals))])
            if (
                not isinstance(labels, list)
                or len(labels) != len(goals)
                or any(
                    not isinstance(label, str)
                    or not label.strip()
                    or not label.isprintable()
                    or len(label) > 96
                    for label in labels
                )
            ):
                return {"error": "Provide one short public title per goal."}
            if team:
                try:
                    team, goals, labels = _team_plan(team, args, goals, labels)
                except ValueError as exc:
                    return {"error": str(exc)}
            required = args.get("required_files")
            if "required_files" in args:
                if (
                    not review
                    or not isinstance(required, list)
                    or len(required) != (1 if team else len(goals))
                    or not all(antigravity.valid_targets(group) for group in required)
                ):
                    return {
                        "error": "For Neon read-only reviews, give one list of required project-relative files per goal."
                    }
                required = [sorted(group) for group in required]
            # Resolve only the requested routes before reserving any worker.
            pins = []
            for entry in team or [r]:
                choice, effort = entry["executor"], entry["effort"]
                selection = routes.resolve(choice, effort, options)
                if not selection:
                    return {"error": "Unavailable executor. Check /orch models."}
                pins.append((choice, effort, selection))
            has_neon = any(choice == "neon" for choice, _, _ in pins)
            cwd = scoped_session_cwd()
            if has_neon:
                from terminal_backends.terminal_scope import terminal_env

                if terminal_env("TERMINAL_ENV", "local") != "local":
                    return {"error": "Antigravity requires a local terminal backend."}
                # Public context can fall back to the profile folder. Require
                # agreement with the actual session binding; never take a fallback.
                if not cwd or (
                    hasattr(ctx, "session_cwd") and ctx.session_cwd() != cwd
                ):
                    return {"error": "Select a local project first."}
                path = Path(cwd).resolve(strict=True)
                if (
                    path != Path(cwd)
                    or not path.is_dir()
                    or path == Path.home().resolve()
                    or path.parent == path
                    or path.is_relative_to(get_hermes_home().resolve())
                ):
                    return {"error": "Choose a dedicated project directory."}
                if required and not all(
                    antigravity.project_files(path, group) for group in required
                ):
                    return {"error": "Use project files, not directories or links."}
            elif required or (review and not team):
                return {
                    "error": "The read_only restriction requires Neon. No task sent."
                }
            readers = review if team else not has_neon and "tasks" in args
            if not scope:
                return {
                    "error": "No host turn identity. No task sent. Check the session."
                }
            route = dict(**turn, lead=_label(lead[1]), lead_effort=r["lead_effort"])
            assignments = ()
            if team:
                if len({selection for _, _, selection in pins}) != len(pins):
                    return {"error": "Choose distinct executor routes. No task sent."}
                route["executor"] = "Multiple"
                assignments = tuple(
                    {
                        "executor": jobs.public_text(choice),
                        "provider": jobs.public_text(provider),
                        "model": jobs.public_text(model),
                        "effort": effort,
                    }
                    for choice, effort, (provider, model) in pins
                )
                labels = [
                    _label(model) + (f" · {label.strip()}" if "titles" in args else "")
                    for (_, _, (_, model)), label in zip(pins, labels, strict=True)
                ]
            else:
                choice, effort, selection = pins[0]
                route.update(
                    executor="neon" if has_neon else _label(selection[1]), effort=effort
                )
            token = _receipt_token(pins, goals, cwd, team, review, readers, required)
            # A retry must not need a working CLI or pay another spawn budget.
            # submit checks again under its lock, including concurrent retries.
            limit, refusal = 0, None
            if team and pool.recorded(sid, scope, token):
                refusal = "Receipt changed. Verify the earlier job."
            elif team:
                for i, (choice, effort, selection) in enumerate(pins):
                    if stopped() or monotonic() - started >= seconds:
                        refusal = "Multiple preflight interrupted. No task sent."
                        break
                    error = (
                        antigravity.preflight(cwd, effort, started + seconds, stopped)
                        if choice == "neon"
                        else native.preflight(
                            parent, goals[i], choice, effort, selection, readers
                        )
                    )
                    if error:
                        refusal = f"Multiple: {error} No task sent."
                        break
                if stopped() or monotonic() - started >= seconds:
                    refusal = "Multiple preflight interrupted. No task sent."

            # A concurrent caller may have committed while this check failed.
            # Refuse new work only; let submit resolve any existing receipt.
            if not refusal:
                limit, refusal = native.admission(parent, r["effective_children"])

            def work(i, cancel, progress):
                if stopped():
                    return {
                        "ok": False,
                        "code": "interrupted",
                        "error": "Parent stopped.",
                    }
                choice, effort, selection = pins[i if team else 0]
                if choice == "neon":
                    out = neon(
                        goal=goals[i],
                        workdir=cwd,
                        effort=effort,
                        read_only=review,
                        **(
                            {"required_files": required[0 if team else i]}
                            if required
                            else {}
                        ),
                        cancel=cancel,
                        progress=progress,
                    )
                else:
                    out = native.execute(
                        parent,
                        goals[i],
                        choice,
                        effort,
                        selection=selection,
                        cancel=cancel,
                        readers=readers,
                        progress=progress,
                    )
                return dict(out, executor=choice, version=r["version"])

            try:
                # Hold a read snapshot until the receipt commits. A concurrent
                # settings writer can win before this check or after admission,
                # never between the two. Cosmetic changes do not reject work.
                with closing(sqlite3.connect(db)) as con, con:
                    con.execute("BEGIN")
                    _, current_route, _, cap = routes.load(con, sid)
                    if cap != r["children"] or any(
                        current_route[k] != r[k]
                        for k in (
                            "enabled",
                            "lead",
                            "lead_effort",
                            "executor",
                            "effort",
                            "executors",
                        )
                    ):
                        return {
                            "error": "Orchestration changed before admission. Check settings. No task sent."
                        }
                    jid, origin = pool.submit(
                        sid,
                        token,
                        len(goals),
                        limit,
                        work,
                        scope=scope,
                        refusal=refusal,
                        charge=lambda: native.charge(parent, len(goals)),
                        principal=(r["lead"], r["lead_effort"], lead),
                        goals=tuple(jobs.public_text(g) for g in goals),
                        titles=tuple(
                            jobs.public_text(label.strip())[:96] for label in labels
                        ),
                        prefix=antigravity.REVIEW_PROMPT if review and has_neon else "",
                        route=route,
                        assignments=assignments,
                        writer=""
                        if readers or review
                        else str(Path(cwd).resolve())
                        if cwd
                        else "*",
                    )
            except ValueError:
                return {"error": "Queue full or closed. No job admitted."}
            if jid is None:
                return {"error": origin}
            seconds = min(seconds, 8.0)
        else:
            origin = "join"
        if origin == "pending":
            previous = pool.get(sid, jid, 0)
            return {
                "job_id": jid,
                "origin": origin,
                "ok": False,
                "state": previous.get("state", "uncertain"),
                "error": "Earlier write pending or uncertain. No new task sent. Check that job and its effects before proceeding.",
            }
        # The host clock already runs during catalogue resolution and admission.
        remaining = max(0.0, seconds - (monotonic() - started))
        result = pool.get(
            sid,
            jid,
            remaining,
            stopped,
            scope=scope if follow else None,
            authorized=lambda *pin: native.matches(parent, *pin),
        )
        if "job_id" not in result:
            return result
        if origin != "join" or "origin" not in result:
            result["origin"] = origin
        if (
            result.get("total") == 1
            and result.get("state") == "complete"
            and "results" in result
            and "route" not in result["results"][0]
        ):
            (item,) = result.pop("results")
            return dict(item, **{k: v for k, v in result.items() if k != "ok"})
        return result

    def execute(args, **kw):
        try:
            response = dispatch(args, **kw)
            if (
                isinstance(args, dict)
                and "job_id" not in args
                and response.get("origin") != "pending"
            ):
                response["admitted"] = response.get("origin") in ("new", "duplicate")
            return json.dumps(response, ensure_ascii=False)
        except Exception as exc:  # noqa: BLE001 - keep credential-bearing SDK errors out of model context
            return json.dumps(
                {
                    "ok": False,
                    "error": f"Worker unavailable ({type(exc).__name__}). Check orch_status and artifacts. Do not automatically retry.",
                }
            )

    ctx.register_hook("pre_llm_call", instruction)
    ctx.register_hook("pre_tool_call", guard)
    ctx.register_hook("on_session_end", native.observe_end)
    ctx.register_tool(
        "orch_execute",
        "hermes_orchestrator",
        {
            "name": "orch_execute",
            "description": "Start a goal or independent tasks. Multiple: send to the team or exact targets. Wait with job_id only, never resubmit. No secrets.",
            "parameters": {
                "type": "object",
                "properties": {
                    "job_id": {
                        "type": "string",
                        "description": "Wait for this job or explicitly inspect an earlier result. Never use a past ID for a fresh request.",
                    },
                    "cancel": {"type": "boolean"},
                    "tasks": {
                        "type": "array",
                        "minItems": 1,
                        "maxItems": 32,
                        "items": {"type": "string", "maxLength": 16000},
                        "description": "Multiple: one task per explicit target, in targets order. Single: native file analysis or Neon tasks (read_only=true for parallel reviews).",
                    },
                    "targets": {
                        "type": "array",
                        "minItems": 1,
                        "maxItems": 32,
                        "uniqueItems": True,
                        "items": {"type": "string", "minLength": 1},
                        "description": "Multiple only: exact keys from orch_status.executors[].executor. Required for tasks or writes. Omit for a shared read-only goal to all. Results follow saved team order.",
                    },
                    "goal": {"type": "string", "minLength": 1, "maxLength": 16000},
                    "titles": {
                        "type": "array",
                        "minItems": 1,
                        "maxItems": 32,
                        "items": {"type": "string", "minLength": 1, "maxLength": 96},
                        "description": "Public activity labels in task order, one per goal. No secrets or private context.",
                    },
                    "required_files": {
                        "type": "array",
                        "minItems": 1,
                        "maxItems": 32,
                        "items": {
                            "type": "array",
                            "minItems": 1,
                            "maxItems": 32,
                            "items": {
                                "type": "string",
                                "minLength": 1,
                                "maxLength": 512,
                            },
                        },
                        "description": 'Neon read_only only. Multiple: one group for Neon, e.g. [["src/main.py"]]. Single: one group per goal. No directories, absolute paths or globs.',
                    },
                    "read_only": {
                        "type": "boolean",
                        "description": "Multiple defaults to true (file readers). Set false with explicit targets for authorized edits. Single: Neon only, set true for reviews or no-edit tasks.",
                    },
                },
                "additionalProperties": False,
            },
        },
        execute,
        check_fn=lambda: True,
    )

    def retention(params, *, session_id, **kw):
        # The gateway has already checked session:control. The profile owns
        # the preference; there is no caller-provided user or chat selector.
        if (
            not isinstance(session_id, str)
            or not session_id.strip()
            or not isinstance(params, dict)
            or params.get("session_id", session_id) != session_id
        ):
            return {"error": "Scoped session required."}
        keys = set(params) - {"session_id", "profile"}
        try:
            if not keys:
                return pool.retention()
            if keys == {"save"} and type(params["save"]) is bool:
                return pool.retention(params["save"])
            if keys == {"clear"} and params["clear"] is True:
                return pool.purge()
        except sqlite3.Error:
            return {
                "error": "Summary storage unavailable. Refresh and check your preference."
            }
        return {"error": "Invalid retention request."}

    def activity(params, *, session_id, **kw):
        if (
            not isinstance(session_id, str)
            or not session_id
            or not isinstance(params, dict)
            or params.get("session_id", session_id) != session_id
            or set(params)
            - {"session_id", "profile", "action", "job_id", "index", "history"}
        ):
            return {"error": "Scoped session required."}
        if (
            set(params) <= {"session_id", "profile", "history"}
            and type(params.get("history", False)) is bool
        ):
            return pool.activity(session_id, history=params.get("history", False))
        if "history" in params:
            return {"error": "Invalid activity request."}
        jid = params.get("job_id")
        if (
            params.get("action") == "cancel"
            and isinstance(jid, str)
            and "index" not in params
        ):
            return pool.cancel(session_id, jid)
        if params.get("action") == "stop" and isinstance(jid, str):
            return pool.cancel_one(session_id, jid, params.get("index"))
        if params.get("action") == "detail" and isinstance(jid, str):
            return pool.detail(session_id, jid, params.get("index"))
        return {"error": "Invalid activity request."}

    ctx.register_rpc("retention", retention)
    ctx.register_rpc("activity", activity)
    ctx.register_rpc("settings", settings)
    ctx.register_tool(
        "orch_status",
        "hermes_orchestrator",
        {
            "name": "orch_status",
            "description": "Inspect this conversation’s routing and recent job IDs.",
            "parameters": {
                "type": "object",
                "properties": {},
                "additionalProperties": False,
            },
        },
        status,
        check_fn=lambda: True,
    )

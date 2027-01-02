"""One scheduler per loaded profile. SQLite records admission, never prompts or outputs."""

import re
import sqlite3
import time
from collections import Counter, deque
from contextlib import closing, suppress
from contextvars import copy_context
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path
from threading import Event, RLock, Thread
from uuid import uuid4

from . import summary as archive


def overlaps(left, right):
    return bool(
        left
        and right
        and (
            "*" in (left, right)
            or Path(left).is_relative_to(right)
            or Path(right).is_relative_to(left)
        )
    )


def window():
    from agent.tool_executor import (
        _resolve_concurrent_tool_timeout,
        _resolve_sequential_tool_timeout,
    )

    limits = [_resolve_concurrent_tool_timeout(), _resolve_sequential_tool_timeout()]
    return min([240.0] + [n * 0.8 for n in limits if n and n > 0])


_STAGES = {
    "native_read": "Reading file",
    "native_search": "Searching files",
    "native_tool": "Using tool",
    "native_update": "Processing",
    "login": "Checking CLI login",
    "catalog": "Checking CLI models",
    "init": "Starting CLI",
    "cli_read": "File read",
    "cli_read_error": "Exploratory read failed",
    "execution": "CLI update",
    "exit": "Waiting for CLI exit",
}


_PRIVATE = re.compile(
    r"<(/?)(think(?:ing)?|reasoning|analysis|scratchpad)\b([^<>]*)>", re.IGNORECASE
)
_INLINE = re.compile(
    r"(?i)\b(?:bearer\s+|(?:[\w-]{1,64}[_-])?(?:token|secret|password|passwd|api[_-]?key|accessToken)[\"']?\s*[:=]\s*)"
)


def public_text(value):
    # Never assemble a prompt from session context or serialize provider objects.
    if not isinstance(value, str) or not value:
        return ""
    from agent.redact import redact_for_egress

    # Fail closed for nested/unfinished private spans and channel markers.
    value = re.split(
        r"<[|｜]channel[|｜]>\s*analysis", value, maxsplit=1, flags=re.IGNORECASE
    )[0]
    parts, stack, pos = [], [], 0
    for match in _PRIVATE.finditer(value):
        name = match[2].lower()
        if match[1]:
            if match[3].strip() or not stack or stack.pop() != name:
                return ""
        else:
            if not stack:
                parts.append(value[pos : match.start()])
            stack.append(name)
        pos = match.end()
    if not stack:
        parts.append(value[pos:])
    text = redact_for_egress("".join(parts), urls=True)
    # Also hide short, inline assignments below the host's token-length threshold.
    return "\n".join(
        line[: m.end()] + "***" if (m := _INLINE.search(line)) else line
        for line in text.split("\n")
    )


def _ms(seconds):
    return max(0, int(seconds * 1000))


@dataclass
class Item:
    updated: float
    started: float | None = None
    finished: float | None = None
    state: str = "queued"
    stage: str = "Waiting for a slot"
    stop_requested: bool = False

    stop: Event = field(default_factory=Event)
    identity: dict = field(default_factory=dict)
    events: deque = field(default_factory=lambda: deque(maxlen=64))

    def record(self, stage):
        self.updated = time.monotonic()
        self.stage = stage
        self.events.append({"elapsed_ms": self.elapsed(self.updated), "stage": stage})

    def elapsed(self, now):
        if self.started is None:
            return 0
        end = now if self.finished is None else self.finished
        return _ms(end - self.started)

    def start(self):
        self.updated = self.started = time.monotonic()
        self.state = "running"
        self.record("Processing")

    def finish(self, result):
        self.updated = self.finished = time.monotonic()
        if result.get("ok"):
            self.state = (
                "warning"
                if result.get("warning")
                or result.get("status") == "completed_with_warnings"
                else "completed"
            )
        elif result.get("code") in ("cancelled", "interrupted"):
            self.state = result["code"]
        else:
            self.state = "failed"
        self.record(self.state.capitalize())

    def snapshot(self, index, now, title):
        return dict(
            index=index,
            stop_requested=self.stop_requested,
            state=self.state,
            title=title or f"Task {index + 1}",
            stage=self.stage,
            elapsed_ms=self.elapsed(now),
            activity_ms=_ms(now - self.updated),
            **self.identity,
        )


@dataclass
class Batch:
    chat: str
    limit: int
    run: object
    results: list
    writer: str = ""
    route: dict = field(default_factory=dict)
    # Ordered pins stay in memory, including for workers cancelled before start.
    assignments: tuple = ()
    goals: tuple = ()
    titles: tuple = ()
    prefix: str = ""
    scope: str = ""
    principal: tuple = ()
    started: float = field(default_factory=lambda: time.monotonic())
    items: list = field(init=False)
    context: object = field(default_factory=copy_context)
    stop: Event = field(default_factory=Event)
    done: Event = field(default_factory=Event)
    progress: dict = field(default_factory=dict)
    cursor: int = 0
    active: int = 0
    epoch: int | None = None
    save_failed: bool = False
    peak: int = 0
    queued_initial: int = 0
    finished: float = 0
    ended_at: float | None = None

    def __post_init__(self):
        self.items = [Item(self.started) for _ in self.results]
        for item, pin in zip(self.items, self.assignments, strict=False):
            item.identity["route"] = pin

    def summary(self, now):
        states = Counter(item.state for item in self.items)
        return {
            "counts": {key: states[key] for key in archive.OUTCOMES},
            "running": states["running"],
            "queued": states["queued"],
            "stopping": states["stopping"],
            "peak": self.peak,
            "limit": self.limit,
            "queued_initial": self.queued_initial,
            "elapsed_ms": _ms(
                (self.finished if self.done.is_set() else now) - self.started
            ),
            "total": len(self.items),
            "stop_requested": any(item.stop_requested for item in self.items),
            "route": archive.public_route(self.route),
        }

    def metadata(self, jid, now):
        summary = self.summary(now)
        row = {
            "job_id": jid,
            "state": self.state(),
            "summary": summary,
            "total": summary["total"],
            "completed": sum(summary["counts"].values()),
        }
        if self.save_failed:
            row["save_failed"] = True
        if self.ended_at is not None:
            row["ended_at"] = self.ended_at
        return row

    def snapshot(self, jid, now):
        row = self.metadata(jid, now)
        return dict(
            row,
            limit=self.limit,
            elapsed_ms=row["summary"]["elapsed_ms"],
            activity_ms=_ms(now - max(i.updated for i in self.items)),
            items=[
                item.snapshot(i, now, self.titles[i] if self.titles else "")
                for i, item in enumerate(self.items)
            ],
            **self.route,
        )

    def stop_item(self, index):
        item = self.items[index]
        if item.state in ("queued", "running"):
            item.stop_requested = True
        if item.state == "queued":
            self.results[index] = {"ok": False, "code": "cancelled"}
            item.finish(self.results[index])
        elif item.state == "running":
            item.stop.set()
            item.state = "stopping"
            item.record("Waiting for executor to stop")
        return item.state

    def state(self):
        if self.stop.is_set():
            return "cancelled" if self.done.is_set() else "stopping"
        return "complete" if self.done.is_set() else "running"


class Supervisor:
    def __init__(self, path):
        self.path = path
        self.lock = RLock()
        self.jobs = {}
        self.lookups = {}  # Last explicit historical read per chat, never archived.
        self.closed = False
        with closing(sqlite3.connect(path)) as con, con:
            con.execute(
                "CREATE TABLE IF NOT EXISTS receipts (chat TEXT, token TEXT, id TEXT PRIMARY KEY, state TEXT, UNIQUE(chat,token))"
            )

            con.execute(
                "CREATE TABLE IF NOT EXISTS requests (id TEXT PRIMARY KEY, request_key TEXT UNIQUE)"
            )
        with (
            suppress(sqlite3.Error),
            closing(sqlite3.connect(path, timeout=0)) as con,
            con,
        ):
            if archive.exists(con, "summaries"):
                archive.prune(con)

    def retention(self, save=None):
        return archive.retention(self.path, save)

    def purge(self):
        return archive.retention(self.path, purge=True)

    @staticmethod
    def _request(con, chat, scope, token):
        # Persist only a digest, never raw turn IDs, paths, goals or settings.
        key = sha256(repr((chat, scope, token)).encode()).hexdigest()
        prior = con.execute(
            "SELECT id FROM requests JOIN receipts USING(id) WHERE request_key=? AND chat=?",
            (key, chat),
        ).fetchone()
        return key, prior

    def recorded(self, chat, scope, token):
        with closing(sqlite3.connect(self.path)) as con:
            _, prior = self._request(con, chat, scope, token)
            return prior is not None

    def submit(
        self,
        chat,
        token,
        count,
        limit,
        run,
        writer="",
        *,
        route=None,
        assignments=(),
        goals=(),
        titles=(),
        prefix="",
        scope=None,
        refusal=None,
        charge=None,
        principal=(),
    ):
        with self.lock, closing(sqlite3.connect(self.path)) as con, con:
            if (
                self.closed
                or not 1 <= count <= 32
                or (assignments and len(assignments) != count)
            ):
                raise ValueError("invalid admission")
            # Acquire the commit lock before charging. In rollback-journal
            # mode an IMMEDIATE writer can still lose COMMIT to a reader.
            con.execute("BEGIN EXCLUSIVE")
            row = con.execute(
                "SELECT id,state FROM receipts WHERE chat=? AND token=?", (chat, token)
            ).fetchone()
            if scope is None:
                if row:
                    return row[0]
            else:
                # The scoped key protects retries even after later requests.
                key, prior = self._request(con, chat, scope, token)
                if prior:
                    return prior[0], "duplicate"
                if row and writer and row[1] == "started":
                    return row[0], "pending"
            # Only new work needs a positive limit and permission to spawn.
            # Resolve existing receipts first, even during a policy outage.
            if refusal:
                return None, refusal
            if limit < 1:
                raise ValueError("invalid admission")
            self._expire()
            pending = sum(
                len(b.results)
                for b in self.jobs.values()
                if not b.done.is_set() and b.chat == chat
            )
            if pending + count > 64:
                raise ValueError("queue full")
            jid = uuid4().hex[:20]
            if scope is not None:
                # Keep the newest receipt visible to 0.3 on rollback. Rotate
                # its predecessor atomically, retaining its ID and state.
                if row:
                    con.execute(
                        "UPDATE receipts SET token=? WHERE id=?",
                        ("prior:" + row[0], row[0]),
                    )
                con.execute("INSERT INTO requests VALUES(?,?)", (jid, key))
            try:
                epoch = archive.epoch(con)
                save_failed = False
            except sqlite3.Error:
                epoch = None
                save_failed = True
            con.execute(
                "INSERT INTO receipts VALUES(?,?,?,?)", (chat, token, jid, "started")
            )
            # Charge last, under the same lock and write transaction as the
            # receipt. A refusal must also undo any prior receipt rotation.
            if charge is not None and (reason := charge()):
                con.rollback()
                return None, reason
            con.commit()  # A crash after this point must never cause a replay.
            self.lookups.pop(chat, None)
            self.jobs[jid] = Batch(
                chat,
                limit,
                run,
                [None] * count,
                writer,
                epoch=epoch,
                save_failed=save_failed,
                route=dict(route or {}),
                assignments=assignments,
                goals=goals,
                titles=titles,
                prefix=prefix,
                scope=scope,
                principal=principal,
            )
            self._schedule()
            batch = self.jobs[jid]
            batch.queued_initial = sum(item.state == "queued" for item in batch.items)
            return (jid, "new") if scope is not None else jid

    def _expire(self):
        completed = [(b.finished, j) for j, b in self.jobs.items() if b.done.is_set()]
        for n, (t, j) in enumerate(sorted(completed, reverse=True)):
            if n >= 64 or time.monotonic() - t > 3600:
                expired = self.jobs.pop(j)
                if self.lookups.get(expired.chat) == j:
                    self.lookups.pop(expired.chat)

    def _schedule(self):
        # Called under lock. Reserve a slot before starting a thread; never build queued children.
        live = [b for b in self.jobs.values() if not b.done.is_set()]
        for jid, b in self.jobs.items():
            if b.done.is_set() or b.stop.is_set() or self.closed:
                continue
            peers = [p for p in live if p.chat == b.chat]
            cap = min(p.limit for p in peers)
            while b.cursor < len(b.results) and sum(p.active for p in peers) < cap:
                if b.writer and any(
                    # Only peers within one explicit Multiple assignment may
                    # write together. Other batches keep the project fence.
                    p.active
                    and not (p is b and b.assignments)
                    and overlaps(p.writer, b.writer)
                    for p in live
                ):
                    break
                i = b.cursor
                b.cursor += 1
                if b.results[i] is not None:
                    continue
                b.items[i].start()
                b.active += 1
                try:
                    Thread(
                        target=b.context.copy().run,
                        args=(self._work, jid, b, i),
                        daemon=True,
                    ).start()
                    b.peak = max(b.peak, b.active)
                except Exception:  # noqa: BLE001 - never forward provider exceptions
                    b.active -= 1
                    b.results[i] = {"ok": False, "error": "Could not start worker."}
                    b.items[i].finish(b.results[i])
                    self._finish(jid, b)

    def _work(self, jid, b, i):
        def progress(stage, updates):
            with self.lock:
                item = b.items[i]
                if item.finished is not None:
                    return
                if stage == "native_identity":
                    sub, sid = updates
                    item.identity.update(subagent_id=sub, child_session_id=sid)
                    item.record("Hermes session started")
                elif stage in _STAGES and type(updates) is int:
                    item.record(
                        "CLI initialized"
                        if stage == "execution" and updates == 0
                        else _STAGES[stage]
                    )
                    if not stage.startswith("native_"):
                        # Legacy join/status reports the watchdog phase, not individual reads.
                        phase = "execution" if stage.startswith("cli_") else stage
                        b.progress[i] = (phase, updates)

        result = {"ok": False, "code": "cancelled"}
        try:
            stop = b.items[i].stop
            if not stop.is_set():
                value = b.run(i, stop, progress)
                if not isinstance(value, dict):
                    raise ValueError
                result = value
        except Exception:  # noqa: BLE001 - never forward provider exceptions
            result = {
                "ok": False,
                "error": "Worker unavailable. Check artifacts. No fallback.",
            }
        finally:
            with self.lock:
                b.results[i] = result
                b.items[i].finish(result)
                b.active -= 1
                b.progress.pop(i, None)
                self._finish(jid, b)
                self._schedule()

    def _finish(self, jid, b):
        if b.done.is_set() or b.active or any(row is None for row in b.results):
            return
        b.run = b.context = None
        b.finished = time.monotonic()
        b.ended_at = time.time()
        b.done.set()
        sql = "UPDATE receipts SET state=? WHERE chat=? AND id=?"
        args = (b.state(), b.chat, jid)
        try:
            # Exactly one commit on the normal path. Optional data must not
            # introduce a second lock acquisition or an independent fsync.
            with closing(sqlite3.connect(self.path)) as con, con:
                if con.execute(sql, args).rowcount:
                    archive.store(con, jid, b)
        except (sqlite3.Error, OverflowError, ValueError, TypeError):
            if b.epoch is not None:
                # SQLITE_FULL and RAISE(ROLLBACK) can undo the entire transaction,
                # even with a savepoint. Retry only the idempotent receipt update.
                b.save_failed = True
                with (
                    suppress(sqlite3.Error),
                    closing(sqlite3.connect(self.path, timeout=0)) as con,
                    con,
                ):
                    con.execute(sql, args)

    def get(self, chat, jid, seconds, interrupted=None, *, scope=None, authorized=None):
        until = time.monotonic() + seconds
        with self.lock:
            self._expire()
            b = self.jobs.get(jid)
            if (
                b
                and b.chat == chat
                and authorized
                and (not b.principal or not authorized(*b.principal))
            ):
                return {
                    "error": "Reconcile the original leader before retrieving results.",
                    "job_id": jid,
                }
            historical = bool(b and scope and scope != b.scope and b.done.is_set())
        if b is None or b.chat != chat:
            try:
                rows = archive.history(self.path, chat, jid=jid) if jid else []
            except sqlite3.Error:
                return {"error": "Receipt unavailable. Check artifacts. Do not retry."}
            if not rows:
                return {"error": "Unknown job."}
            return dict(
                rows[0],
                ok=False,
                error="No live result. Verify artifacts before clearing the receipt. Do not retry.",
            )
        while not b.done.is_set() and (left := until - time.monotonic()) > 0:
            if interrupted and interrupted():
                return self.cancel(chat, jid)
            b.done.wait(min(left, 0.25))
        with self.lock:
            info = b.metadata(jid, time.monotonic())
            if not b.done.is_set():
                return dict(
                    info,
                    active=b.active,
                    progress=dict(b.progress),
                    next="Call orch_execute with only this job_id. Do not resubmit or finish the turn.",
                )
            if historical:
                info.update(origin="reused", age_ms=_ms(time.monotonic() - b.finished))
                if self.jobs.get(jid) is b:
                    self.lookups[chat] = jid
            results = b.results
            if b.assignments:
                results = [
                    dict(result, route=pin, executor=pin["executor"])
                    for result, pin in zip(results, b.assignments, strict=True)
                ]
            return dict(
                info,
                results=results,
                ok=not b.stop.is_set() and all(x.get("ok") for x in b.results),
            )

    def leader_cancel(self, chat, jid, authorized):
        with self.lock:
            self._expire()
            b = self.jobs.get(jid)
            if not b or b.chat != chat:
                return {"error": "Unknown job."}
            if not b.principal or not authorized(*b.principal):
                return {"error": "Reconcile the original leader or use /orch cancel."}
            return self.cancel(chat, jid)

    def cancel(self, chat, jid):
        with self.lock:
            b = self.jobs.get(jid)
            if b and b.chat == chat and not b.done.is_set():
                b.stop.set()
                for i in range(len(b.items)):
                    b.stop_item(i)
                self._finish(jid, b)
                self._schedule()
            # Cancellation is a control operation, never a result retrieval path.
            receipt = self.get(chat, jid, 0)
            return {k: receipt[k] for k in ("job_id", "state", "error") if k in receipt}

    def _owner(self, chat, jid, index):
        # Called with the lock held through lookup and the control action.
        self._expire()
        b = self.jobs.get(jid)
        if b and b.chat == chat and type(index) is int and 0 <= index < len(b.items):
            return b
        return None

    def cancel_one(self, chat, jid, index):
        with self.lock:
            if not (b := self._owner(chat, jid, index)):
                return {"error": "Unknown task."}
            state = b.stop_item(index)
            self._finish(jid, b)
            self._schedule()
            return {"job_id": jid, "index": index, "state": state}

    def detail(self, chat, jid, index):
        with self.lock:
            if not (b := self._owner(chat, jid, index)):
                return {"error": "Unknown task."}
            result = b.results[index] or {}
            events = [event.copy() for event in b.items[index].events]
            identity = b.items[index].identity.copy()
            goal = b.goals[index] if b.goals else ""
            prefix = (
                b.prefix
                if not b.assignments or b.assignments[index]["executor"] == "neon"
                else ""
            )
        # Keep redaction out of the scheduler's critical section.
        return dict(
            goal=goal,
            prompt=prefix + goal,
            output=public_text(result.get("output")) if result.get("ok") else "",
            error=public_text(result.get("error") or result.get("warning")),
            events=events,
            **identity,
        )

    def activity(self, chat, history=False):
        with self.lock:
            self._expire()
            now = time.monotonic()
            rows = []
            remaining = 8
            for jid, b in reversed(self.jobs.items()):
                if b.chat != chat:
                    continue
                if b.done.is_set():
                    if not remaining:
                        continue
                    remaining -= 1
                row = b.snapshot(jid, now)
                if history and self.lookups.get(chat) == jid:
                    row["reused_age_ms"] = _ms(now - b.finished)
                rows.append(row)
        if remaining and history:
            seen = {row["job_id"] for row in rows}
            with suppress(sqlite3.Error):
                previous = archive.history(self.path, chat, limit=len(rows) + remaining)
                # Keep SQLite outside the scheduler lock. Do not turn a job
                # admitted since the snapshot into an orphaned receipt.
                with self.lock:
                    seen.update(self.jobs)
                for old in previous:
                    if old["job_id"] in seen:
                        continue
                    if "summary" in old:
                        data = old["summary"]
                        old.update(
                            data["route"],
                            elapsed_ms=data["elapsed_ms"],
                            limit=data["limit"],
                        )
                    rows.append(old)
                    remaining -= 1
                    if not remaining:
                        break
        return {"jobs": rows}

    def recent(self, chat):
        try:
            rows = archive.history(self.path, chat)
        except sqlite3.Error:
            rows = None
        with self.lock:
            self._expire()
            now = time.monotonic()
            if rows is None:
                rows = [
                    {"job_id": jid}
                    for jid, b in reversed(self.jobs.items())
                    if b.chat == chat
                ][:8]
            for index, old in enumerate(rows):
                jid = old["job_id"]
                b = self.jobs.get(jid)
                if b and b.chat == chat:
                    rows[index] = b.metadata(jid, now)
                    if not b.done.is_set():
                        rows[index].update(active=b.active, progress=dict(b.progress))
        return rows

    def clear(self, chat, jid):
        with self.lock, closing(sqlite3.connect(self.path)) as con, con:
            b = self.jobs.get(jid)
            if b and (b.chat != chat or not b.done.is_set()):
                return False
            removed = con.execute(
                "DELETE FROM receipts WHERE chat=? AND id=?", (chat, jid)
            ).rowcount
            if removed:
                con.execute("DELETE FROM requests WHERE id=?", (jid,))
                # Old or incompatible optional storage may not have a job key.
                if any(
                    col[1] == "jid"
                    for col in con.execute("PRAGMA table_info(summaries)")
                ):
                    con.execute("DELETE FROM summaries WHERE jid=?", (jid,))
                if self.lookups.get(chat) == jid:
                    self.lookups.pop(chat)
                self.jobs.pop(jid, None)
            return bool(removed)

    def close(self):
        with self.lock:
            self.closed = True
            pending = []
            for jid, b in list(self.jobs.items()):
                if not b.done.is_set():
                    self.cancel(b.chat, jid)
                    pending.append(b.done)
        # One shared drain budget. Workers need the lock to publish final state.
        deadline = time.monotonic() + 0.75
        for done in pending:
            done.wait(max(0, deadline - time.monotonic()))

"""One scheduler per loaded profile. SQLite records admission, never prompts or outputs."""

import re
import sqlite3
import time
from collections import deque
from contextlib import closing, suppress
from contextvars import copy_context
from dataclasses import dataclass, field
from pathlib import Path
from threading import Event, RLock, Thread
from uuid import uuid4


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
    goals: tuple = ()
    titles: tuple = ()
    prefix: str = ""
    started: float = field(default_factory=time.monotonic)
    items: list = field(init=False)
    context: object = field(default_factory=copy_context)
    stop: Event = field(default_factory=Event)
    done: Event = field(default_factory=Event)
    progress: dict = field(default_factory=dict)
    cursor: int = 0
    active: int = 0
    finished: float = 0

    def __post_init__(self):
        self.items = [Item(self.started) for _ in self.results]

    def snapshot(self, jid, now):
        return dict(
            job_id=jid,
            state=self.state(),
            total=len(self.items),
            completed=sum(i.finished is not None for i in self.items),
            limit=self.limit,
            elapsed_ms=_ms((self.finished or now) - self.started),
            activity_ms=_ms(now - max(i.updated for i in self.items)),
            items=[
                item.snapshot(i, now, self.titles[i] if self.titles else "")
                for i, item in enumerate(self.items)
            ],
            **self.route,
        )

    def stop_item(self, index):
        item = self.items[index]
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
        self.closed = False
        with closing(sqlite3.connect(path)) as con, con:
            con.execute(
                "CREATE TABLE IF NOT EXISTS receipts (chat TEXT, token TEXT, id TEXT PRIMARY KEY, state TEXT, UNIQUE(chat,token))"
            )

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
        goals=(),
        titles=(),
        prefix="",
    ):
        with self.lock, closing(sqlite3.connect(self.path)) as con, con:
            if self.closed or not 1 <= count <= 32 or limit < 1:
                raise ValueError("invalid admission")
            con.execute("BEGIN IMMEDIATE")
            row = con.execute(
                "SELECT id FROM receipts WHERE chat=? AND token=?", (chat, token)
            ).fetchone()
            if row:
                return row[0]
            self._expire()
            pending = sum(
                len(b.results)
                for b in self.jobs.values()
                if not b.done.is_set() and b.chat == chat
            )
            if pending + count > 64:
                raise ValueError("queue full")
            jid = uuid4().hex[:20]
            con.execute(
                "INSERT INTO receipts VALUES(?,?,?,?)", (chat, token, jid, "started")
            )
            con.commit()  # A crash after this point must never cause a replay.
            self.jobs[jid] = Batch(
                chat,
                limit,
                run,
                [None] * count,
                writer,
                route=route or {},
                goals=goals,
                titles=titles,
                prefix=prefix,
            )
            self._schedule()
            return jid

    def _expire(self):
        completed = [(b.finished, j) for j, b in self.jobs.items() if b.done.is_set()]
        for n, (t, j) in enumerate(sorted(completed, reverse=True)):
            if n >= 64 or time.monotonic() - t > 3600:
                self.jobs.pop(j)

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
                    p.active and overlaps(p.writer, b.writer) for p in live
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
                    item.identity = {"subagent_id": sub, "child_session_id": sid}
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
        b.done.set()
        with suppress(sqlite3.Error), closing(sqlite3.connect(self.path)) as con, con:
            con.execute("UPDATE receipts SET state=? WHERE id=?", (b.state(), jid))

    def get(self, chat, jid, seconds, interrupted=None):
        with self.lock:
            self._expire()
            b = self.jobs.get(jid)
            if b is None or b.chat != chat:
                with closing(sqlite3.connect(self.path)) as con:
                    row = con.execute(
                        "SELECT state FROM receipts WHERE chat=? AND id=?", (chat, jid)
                    ).fetchone()
                if not row:
                    return {"error": "Unknown job."}
                return {
                    "job_id": jid,
                    "ok": False,
                    "state": "uncertain" if row[0] == "started" else row[0],
                    "error": "No live result. Verify artifacts before clearing the receipt. Do not retry.",
                }
        until = time.monotonic() + seconds
        while not b.done.is_set() and (left := until - time.monotonic()) > 0:
            if interrupted and interrupted():
                return self.cancel(chat, jid)
            b.done.wait(min(left, 0.25))
        with self.lock:
            info = {
                "job_id": jid,
                "state": b.state(),
                "total": len(b.results),
                "completed": sum(v is not None for v in b.results),
            }
            if not b.done.is_set():
                return dict(
                    info,
                    active=b.active,
                    progress=dict(b.progress),
                    next="Call orch_execute with only this job_id. Do not resubmit or finish the turn.",
                )
            return dict(
                info,
                results=b.results,
                ok=not b.stop.is_set() and all(x.get("ok") for x in b.results),
            )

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
            identity = b.items[index].identity
            goal = b.goals[index] if b.goals else ""
        # Keep redaction out of the scheduler's critical section.
        return dict(
            goal=goal,
            prompt=b.prefix + goal,
            output=public_text(result.get("output")) if result.get("ok") else "",
            error=public_text(result.get("error") or result.get("warning")),
            events=events,
            **identity,
        )

    def activity(self, chat):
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
                rows.append(b.snapshot(jid, now))
            return {"jobs": rows}

    def recent(self, chat):
        with closing(sqlite3.connect(self.path)) as con:
            ids = con.execute(
                "SELECT id FROM receipts WHERE chat=? ORDER BY rowid DESC LIMIT 8",
                (chat,),
            ).fetchall()
        return [
            {
                k: v
                for k, v in self.get(chat, j, 0).items()
                if k in ("job_id", "state", "total", "completed", "active", "progress")
            }
            for (j,) in ids
        ]

    def clear(self, chat, jid):
        with self.lock, closing(sqlite3.connect(self.path)) as con, con:
            b = self.jobs.get(jid)
            if b and (b.chat != chat or not b.done.is_set()):
                return False
            removed = con.execute(
                "DELETE FROM receipts WHERE chat=? AND id=?", (chat, jid)
            ).rowcount
            if removed:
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

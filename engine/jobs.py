"""One scheduler per loaded profile. SQLite records admission, never prompts or outputs."""

import sqlite3
import time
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


@dataclass
class Batch:
    chat: str
    limit: int
    run: object
    results: list
    writer: str = ""
    context: object = field(default_factory=copy_context)
    stop: Event = field(default_factory=Event)
    done: Event = field(default_factory=Event)
    progress: dict = field(default_factory=dict)
    cursor: int = 0
    active: int = 0
    finished: float = 0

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

    def submit(self, chat, token, count, limit, run, writer=""):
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
            self.jobs[jid] = Batch(chat, limit, run, [None] * count, writer)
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
                    self._finish(jid, b)

    def _work(self, jid, b, i):
        def progress(stage, updates):
            with self.lock:
                b.progress[i] = (stage, updates)

        result = {"ok": False, "code": "cancelled"}
        try:
            if not b.stop.is_set():
                value = b.run(i, b.stop, progress)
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
                b.active -= 1
                b.progress.pop(i, None)
                self._finish(jid, b)
                self._schedule()

    def _finish(self, jid, b):
        if b.active or b.cursor < len(b.results):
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
                for i in range(b.cursor, len(b.results)):
                    b.results[i] = {"ok": False, "code": "cancelled"}
                b.cursor = len(b.results)
                self._finish(jid, b)
                self._schedule()
            # Cancellation is a control operation, never a result retrieval path.
            receipt = self.get(chat, jid, 0)
            return {k: receipt[k] for k in ("job_id", "state", "error") if k in receipt}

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
            for jid, b in list(self.jobs.items()):
                if not b.done.is_set():
                    self.cancel(b.chat, jid)

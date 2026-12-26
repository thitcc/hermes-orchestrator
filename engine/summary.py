"""Profile-scoped opt-in, independent of per-conversation routing settings."""

import re
import sqlite3
import time
from contextlib import closing

from hermes_constants import VALID_REASONING_EFFORTS

OUTCOMES = ("completed", "warning", "failed", "cancelled", "interrupted")
ROUTE = ("lead", "lead_effort", "executor", "effort")


def public_route(values):
    # Host model IDs, not arbitrary custom display text, file paths or URLs.
    route = {}
    for key in ("lead", "executor"):
        name = values.get(key)
        if isinstance(name, str) and (
            name in ("GPT-6.3 Astra", "Claude Opus 5.6 [1m]")
            or re.fullmatch(r"(?!sk-)[a-zA-Z0-9][a-zA-Z0-9._+\[\]-]{0,95}", name)
        ):
            route[key] = name
    for key in ("lead_effort", "effort"):
        value = values.get(key)
        if value in ("none", *VALID_REASONING_EFFORTS):
            route[key] = value
    return route


def cutoff():
    return time.time() - 30 * 86400


def prune(con):
    con.execute("DELETE FROM summaries WHERE ended<=?", (cutoff(),))


def exists(con, table):
    return (
        con.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
        ).fetchone()
        is not None
    )


def epoch(con):
    if not exists(con, "optin"):
        return None
    row = con.execute("SELECT epoch FROM optin WHERE id=1 AND enabled=1").fetchone()
    return row[0] if row else None


def retention(path, save=None, *, purge=False):
    if save is not None and type(save) is not bool:
        raise ValueError("Invalid preference.")
    with closing(sqlite3.connect(path, timeout=0.1)) as con, con:
        if purge or save is not None:
            con.execute("BEGIN IMMEDIATE")
        if purge and exists(con, "summaries"):
            con.execute("DELETE FROM summaries")
        if save is True:
            con.execute(
                "CREATE TABLE IF NOT EXISTS optin "
                "(id INTEGER PRIMARY KEY, epoch INTEGER, enabled INTEGER)"
            )
            con.execute(
                """CREATE TABLE IF NOT EXISTS summaries (
                    jid TEXT PRIMARY KEY, ended REAL, elapsed_ms INTEGER,
                    peak INTEGER, ceiling INTEGER, queued_initial INTEGER,
                    stop_requested INTEGER, completed INTEGER, warning INTEGER,
                    failed INTEGER, cancelled INTEGER, interrupted INTEGER,
                    lead TEXT, lead_effort TEXT, executor TEXT, effort TEXT
                )"""
            )
            con.execute(
                "CREATE INDEX IF NOT EXISTS summaries_by_end ON summaries(ended)"
            )
        if save is not None and exists(con, "optin"):
            con.execute(
                "INSERT INTO optin VALUES(1,1,?) ON CONFLICT(id) DO UPDATE "
                "SET epoch=epoch+1, enabled=excluded.enabled WHERE enabled!=excluded.enabled",
                (save,),
            )
        enabled = epoch(con) is not None
        try:
            saved = (
                exists(con, "summaries")
                and con.execute(
                    "SELECT 1 FROM summaries JOIN receipts ON jid=id "
                    "WHERE ended>? AND state IN ('complete','cancelled') LIMIT 1",
                    (cutoff(),),
                ).fetchone()
                is not None
            )
        except sqlite3.OperationalError:
            # A broken aggregate table must not roll back revocation.
            if save is not False:
                raise
            saved = False
        return {"save": enabled, "has_saved": saved}


def store(con, jid, batch):
    # The receipt update already owns the write transaction. Even a brief
    # off/on transition in a different client invalidates this admission.
    if batch.epoch is None or batch.epoch != epoch(con):
        return
    prune(con)
    data = batch.summary(batch.finished)
    inserted = con.execute(
        "INSERT INTO summaries VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            jid,
            batch.ended_at,
            data["elapsed_ms"],
            data["peak"],
            data["limit"],
            data["queued_initial"],
            data["stop_requested"],
            *(data["counts"][key] for key in OUTCOMES),
            *(data["route"].get(key) for key in ROUTE),
        ),
    )
    batch.save_failed = inserted.rowcount != 1


def history(path, chat, *, jid=None, limit=8):
    # Never load prompts, tokens, or even the chat name into a history row.
    with closing(sqlite3.connect(path, timeout=0)) as con:
        con.row_factory = sqlite3.Row
        where = "WHERE chat=?"
        args = [chat]
        if jid is not None:
            where += " AND id=?"
            args.append(jid)
        where += " ORDER BY receipts.rowid DESC LIMIT ?"
        args.append(limit)
        try:
            if exists(con, "summaries"):
                query = (
                    "SELECT id, state, summaries.* FROM receipts LEFT JOIN summaries "
                    "ON jid=id AND ended>? AND state IN ('complete','cancelled') "
                )
                rows = con.execute(query + where, (cutoff(), *args))
                return [_historical(row) for row in rows]
        except (sqlite3.Error, IndexError, TypeError):
            # Incompatible or damaged optional table: keep the original fence.
            pass
        query = "SELECT id, state, NULL AS ended FROM receipts "
        return [_historical(row) for row in con.execute(query + where, args)]


def _historical(row):
    if row["ended"] is None:
        uncertain = row["state"] == "started"
        return {
            "job_id": row["id"],
            "state": "uncertain" if uncertain else row["state"],
            "availability": "uncertain" if uncertain else "receipt",
            "items": [],
        }
    counts = {name: row[name] for name in OUTCOMES}
    total = sum(counts.values())
    data = {
        "counts": counts,
        "running": 0,
        "queued": 0,
        "stopping": 0,
        "peak": row["peak"],
        "limit": row["ceiling"],
        "queued_initial": row["queued_initial"],
        "elapsed_ms": row["elapsed_ms"],
        "total": total,
        "stop_requested": bool(row["stop_requested"]),
        "route": public_route(dict(row)),
    }
    return {
        "job_id": row["id"],
        "state": row["state"],
        "availability": "summary_only",
        "summary": data,
        "items": [],
        "total": total,
        "completed": total,
        "ended_at": row["ended"],
    }

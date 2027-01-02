"""Run from plugin root: HERMES_SOURCE=/absolute/checkout python -B ci/gateway.py.

Use a short TMPDIR and a loopback-only network namespace. The only scripted
component is the local Chat Completions endpoint; no provider credentials.
"""

import asyncio
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import time
from contextlib import closing
from pathlib import Path

from aiohttp import ClientSession, web

CAP = 6
TASKS = [f"CI_ITEM_{i}_END" for i in range(CAP + 1)]
DEADLINE = 6
PROVIDER = "custom:fixture"
MODEL = "synthetic"
ROUTE = f"{PROVIDER}/{MODEL}"
EXECUTORS = [f"reader-{i}" for i in range(len(TASKS))]


def query(path, sql):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        return db.execute(sql).fetchall()


def tool_result(text, started):
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        timeout = any(k in text.lower() for k in ("timed out", "timeout", "deadline"))
        reason = "host timeout" if timeout else "non-JSON tool result"
        elapsed = time.monotonic() - started
        raise AssertionError(f"{reason} after {elapsed:.2f}s (round trip)") from None


async def control(home, verb, **params):
    async with asyncio.timeout(30 if verb == "identify" else 5):
        reader, writer = await asyncio.open_unix_connection(home / "gateway.sock")
        try:
            request = {"protocol": 1, "id": 1, "verb": verb, "params": params}
            writer.write((json.dumps(request) + "\n").encode())
            reply = json.loads(await reader.readline())
            assert reply["ok"], verb
            return reply["result"]
        finally:
            writer.close()
            await writer.wait_closed()


async def check(home, work, desc, peer):
    grant = await control(
        home,
        "session-ticket",
        profile_id=str(home),
        instance_id=desc["instance_id"],
        purpose="interactive",
    )
    origin = desc["api_origin"]
    assert origin.startswith("http://127.0.0.1:")
    protocols = ["hermes-gateway-v1", "hermes-gateway-ticket." + grant["ticket"]]
    db = home / "state.db"

    def admissions():
        if peer.error:
            raise peer.error
        return query(
            db,
            "SELECT target_session_id, request_id, status, outcome "
            "FROM session_admissions",
        )

    async with (
        ClientSession() as client,
        client.ws_connect(origin + "/api/ws", protocols=protocols) as ws,
    ):

        async def rpc(method, **params):
            await ws.send_json(
                {"jsonrpc": "2.0", "id": method, "method": method, "params": params}
            )
            while True:
                item = await ws.receive_json()
                if item.get("id") == method:
                    assert "result" in item, (method, item.get("error", {}).get("code"))
                    return item["result"]

        async def create(label):
            session = await rpc(
                "session.create",
                request_id=f"create-{label}",
                source="desktop",
                toolsets=["hermes_orchestrator", "file"],
                cwd=str(work),
            )
            return session["session_id"]

        async def slash(sid, cmd):
            result = await rpc("slash.exec", session_id=sid, command="orch " + cmd)
            return result["output"]

        a, b = await create("A"), await create("B")
        assert a != b
        retention = "plugin.hermes-orchestrator.retention"
        initial = await rpc(retention, session_id=a)
        assert initial["save"] is False and initial["has_saved"] is False
        if not peer.cancel:
            changed = await rpc(retention, session_id=b, save=True)
            assert changed["save"] is True and changed["has_saved"] is False
            assert (await rpc(retention, session_id=a)) == changed
        settings = "plugin.hermes-orchestrator.settings"
        assert ROUTE in (await rpc(settings, session_id=a, catalog=True))["models"]
        snap = await rpc("session.resume", session_id=a)
        await rpc(
            "session.mutate",
            operation="model",
            request_id="pick",
            session_id=a,
            expected_revision=snap["revision"],
            expected_generation=snap["execution_generation"],
            payload={"provider": PROVIDER, "model": MODEL, "reasoning": "high"},
        )
        conf = await rpc(
            settings,
            session_id=a,
            version=0,
            changes={
                "lead": ROUTE,
                "executor": ROUTE,
                "enabled": True,
                "children": CAP,
                **(
                    {
                        "executors": [
                            {"executor": f"{PROVIDER}/{model}", "effort": "high"}
                            for model in EXECUTORS
                        ]
                    }
                    if peer.multiple
                    else {}
                ),
            },
        )
        assert conf["enabled"] and conf["effective_children"] == CAP
        assert not (await rpc(settings, session_id=b))["enabled"]
        if isinstance(peer, WritingEndpoint):
            await peer.check_writes(rpc, a, admissions, work, conf["executors"])
            return
        turn = {}
        for sid, label in ((a, "A"), (b, "B")):
            result = await rpc(
                "prompt.submit",
                session_id=sid,
                input_id=f"input-{label}",
                text=f"CI_START_{label}",
            )
            assert result["status"] == "queued"
            turn[sid] = result["admission_id"]

        done_b = (b, "input-B", "terminal", "completed")
        min_joins = 2 if peer.reconnect else 1
        while True:
            rows = admissions()
            assert not any(
                s == a and status == "terminal" for s, _, status, _ in rows
            ), "A ended before joins"
            if done_b in rows and peer.joins >= min_joins and len(peer.started) >= CAP:
                break
            await asyncio.sleep(0.05)
        assert sorted(peer.started) == list(range(CAP))

        async def activity(sid=a, **params):
            return await rpc(
                "plugin.hermes-orchestrator.activity", session_id=sid, **params
            )

        async def batch():
            (row,) = (await activity())["jobs"]
            assert row["job_id"] == peer.job and row["limit"] == CAP
            assert row.get("admission_id") == turn[a], "missing or wrong admission"
            summary = row["summary"]
            assert summary["peak"] == summary["limit"] == CAP
            assert summary["queued_initial"] == 1
            assert summary["elapsed_ms"] == row["elapsed_ms"]
            assert summary["total"] == row["total"] == len(TASKS)
            assert sum(summary["counts"].values()) == row["completed"]
            for state in ("queued", "running", "stopping"):
                assert summary[state] == sum(i["state"] == state for i in row["items"])
            assert all(x not in str(row) for x in (*TASKS, "DATA_", "PROBE_CONTENT"))
            return row

        assert await activity(b) == {"jobs": []}
        target = {"job_id": peer.job, "index": 1}
        for op in ("detail", "stop"):
            assert "error" in await activity(b, action=op, **target)
        current = await batch()
        assert current["summary"]["running"] == CAP
        assert current["summary"]["queued"] == 1
        items = current["items"]
        assert len(items) == len(TASKS)
        assert items[-1]["state"] == "queued" and items[-1]["elapsed_ms"] == 0
        assert "subagent_id" not in items[-1] and "child_session_id" not in items[-1]
        roster = (await rpc("subagent.list", session_id=a))["subagents"]
        assert len(roster) == CAP
        for i, row in enumerate(items[:-1]):
            assert row["index"] == i and row["state"] == "running"
            (child,) = [r for r in roster if r["subagent_id"] == row["subagent_id"]]
            assert child["child_session_id"] == row["child_session_id"] and child[
                "goal"
            ] == (TASKS[1] if peer.multiple else TASKS[i])
        detail = await activity(action="detail", **target)
        assert detail["goal"] == detail["prompt"] == TASKS[1]
        assert any(e["stage"] == "Reading file" for e in detail["events"])
        assert "PROBE_CONTENT" not in str(detail)
        sub = detail["subagent_id"]
        assert sub == items[1]["subagent_id"]
        live = await rpc("session.transcript", session_id=a, subagent_id=sub)
        assert (
            live["available"]
            and live["running"]
            and live["child_session_id"] == detail["child_session_id"]
        )
        assert any(row["role"] == "tool" for row in live["rows"])
        foreign = await rpc("session.transcript", session_id=b, subagent_id=sub)
        assert not foreign["available"] and not foreign["rows"]
        if peer.one:
            for idx, state in ((CAP, "cancelled"), (0, "stopping")):
                reply = await activity(action="stop", job_id=peer.job, index=idx)
                assert reply["state"] == state
            interrupt = await rpc(
                "subagent.interrupt", session_id=a, subagent_id=items[2]["subagent_id"]
            )
            assert interrupt["found"]
            async with asyncio.timeout(8):
                while (await batch())["completed"] < 3:
                    await asyncio.sleep(0.1)
        elif peer.cancel:
            cancel = "cancel " + peer.job
            assert await slash(b, "jobs") == "No recent jobs."
            assert await slash(b, cancel) == "Unknown job."
            listing = await slash(a, "jobs")
            prefix = f"{peer.job} · running · 0/{len(TASKS)}"
            assert listing == prefix or listing.startswith(prefix + " · ")
            assert await slash(a, cancel) in ("stopping", "cancelled")
        else:
            assert time.monotonic() - peer.start > DEADLINE
            await ws.close()
            grant = await control(
                home,
                "session-ticket",
                profile_id=str(home),
                instance_id=desc["instance_id"],
                purpose="interactive",
            )
            ws = await client.ws_connect(
                origin + "/api/ws",
                protocols=[
                    "hermes-gateway-v1",
                    "hermes-gateway-ticket." + grant["ticket"],
                ],
            )
            resumed = await rpc("session.resume", session_id=a)
            assert any(
                p["admission_id"] == turn[a] and p["status"] == "started"
                for p in resumed["pending"]
            )
            assert [r.get("subagent_id") for r in (await batch())["items"]] == [
                r.get("subagent_id") for r in items
            ]
        peer.release.set()
        while any(status != "terminal" for _, _, status, _ in admissions()):
            await asyncio.sleep(0.05)
        assert sorted(admissions()) == sorted(
            [(a, "input-A", "terminal", "completed"), done_b]
        )
        terminal = await batch()
        assert terminal["completed"] == len(TASKS)
        summary = terminal["summary"]
        assert summary["elapsed_ms"] >= current["summary"]["elapsed_ms"] > 0
        assert summary["stop_requested"] is (peer.one or peer.cancel)
        assert await activity(b) == {"jobs": []}
        assert await slash(b, "jobs") == "No recent jobs."
        listing = await slash(a, "jobs")
        prefix = f"{peer.job} · {terminal['state']} · {len(TASKS)}/{len(TASKS)}"
        assert listing.startswith(prefix + " · ")
        states = [r["state"] for r in terminal["items"]]
        for state in ("completed", "warning", "failed", "cancelled", "interrupted"):
            count = states.count(state)
            assert summary["counts"][state] == count
            if count:
                label = "succeeded" if state == "completed" else state
                assert f"{count} {label}" in listing
        if peer.one:
            assert states == [
                "cancelled",
                "completed",
                "interrupted",
                "completed",
                "completed",
                "completed",
                "cancelled",
            ], states
        elif peer.cancel:
            assert states[-1] == "cancelled" and set(states) <= {
                "cancelled",
                "completed",
            }
        else:
            assert set(states) == {"completed"}
        if not peer.cancel:
            assert (await activity(action="detail", **target))["output"] == "DATA_1"
            page = await rpc(
                "session.transcript",
                session_id=a,
                subagent_id=sub,
                cursor=live["next_cursor"],
            )
            assert (
                page["available"]
                and not page["running"]
                and "DATA_1" in str(page["rows"])
            )
        saved = await rpc(retention, session_id=a)
        assert saved["save"] is (not peer.cancel)
        assert saved["has_saved"] is (not peer.cancel)
        verify(db, home, peer, a, b, summary)
        if peer.reconnect:
            # A later turn may inspect the old job, not claim it or run it again.
            follow = await rpc(
                "prompt.submit", session_id=a, input_id="status-A", text="CI_STATUS_A"
            )
            assert follow["status"] == "queued"
            assert follow["admission_id"] and follow["admission_id"] != turn[a]
            while (a, "status-A", "terminal", "completed") not in admissions():
                await asyncio.sleep(0.05)
            assert peer.status["job_id"] == peer.job
            assert peer.status["summary"] == (await batch())["summary"] == summary
            assert sorted(peer.started) == list(range(len(TASKS)))
            assert len(admissions()) == 3
            assert await rpc(retention, session_id=a) == saved
        await ws.close()


def verify(db, home, peer, a, b, summary):
    tools = query(
        db, "SELECT session_id, content FROM messages WHERE role='tool' ORDER BY id"
    )
    results = [json.loads(text) for sid, text in tools if sid == a]
    assert len(results) == peer.joins + 1
    assert all(r["job_id"] == peer.job for r in results)
    assert [r["origin"] for r in results] == ["new"] + ["join"] * peer.joins
    assert all(r["state"] in ("running", "stopping") for r in results[:-1])
    assert results[0]["summary"]["queued"] == 1
    final = results[-1]
    assert final["summary"] == summary
    if peer.multiple:
        assert summary["route"]["executor"] == "Multiple"
        assert [r["route"]["model"] for r in final["results"]] == EXECUTORS
    assert all(
        key not in str(summary)
        for key in (*TASKS, "DATA_", "PROBE_CONTENT", "admission_id", "session_id")
    )
    state = "cancelled" if peer.cancel else "complete"
    assert final["state"] == state and final["ok"] is (not peer.cancel and not peer.one)
    assert final["completed"] == len(TASKS)
    if peer.one:
        assert sorted(peer.started) == list(range(CAP))
        assert [final["results"][i]["code"] for i in (0, 2, CAP)] == [
            "cancelled",
            "interrupted",
            "cancelled",
        ]
        assert all(final["results"][i]["output"] == f"DATA_{i}" for i in (1, 3, 4, 5))
    elif peer.cancel:
        assert sorted(peer.started) == list(range(CAP))
        assert final["results"][CAP] == {"ok": False, "code": "cancelled"}
    else:
        assert sorted(peer.started) == list(range(len(TASKS)))
        assert [x["output"] for x in final["results"]] == [
            f"DATA_{i}" for i in range(len(TASKS))
        ]
    assert query(
        home / "orchestrator/receipts.sqlite3", "SELECT id, state FROM receipts"
    ) == [(peer.job, state)]
    replies = query(
        db,
        "SELECT session_id, content FROM messages "
        "WHERE role='assistant' AND tool_calls IS NULL",
    )
    assert sorted((s, c) for s, c in replies if s in (a, b)) == sorted(
        [(a, "CI_DONE_A"), (b, "CI_DONE_B")]
    )


class Endpoint:
    def __init__(self, scenario):
        self.cancel = scenario == "cancel"
        self.one = scenario == "individual"
        self.multiple = scenario == "multiple"
        self.reconnect = scenario == "reconnect" or self.multiple
        self.release = asyncio.Event()
        self.started = []
        self.joins = 0
        self.job = None
        self.last_started = asyncio.Event()
        self.start = 0
        self.sent = 0
        self.status = None
        self.error = None

    async def step(self, body):
        users = str([m["content"] for m in body["messages"] if m["role"] == "user"])
        if self.multiple and body["model"] in EXECUTORS:
            assert TASKS[1] in users and "DATA_" not in users
            assert {tool["function"]["name"] for tool in body["tools"]} <= {
                "read_file",
                "search_files",
            }
        else:
            assert body["model"] == MODEL
        for i, task in enumerate(TASKS):
            if task in users:
                if self.multiple:
                    i = EXECUTORS.index(body["model"])
                if i == 1:
                    tools = [m for m in body["messages"] if m["role"] == "tool"]
                    if not tools:
                        return {"path": "probe.txt"}
                    assert "PROBE_CONTENT" in str(tools)
                self.started.append(i)
                if i == CAP:
                    assert self.release.is_set() and not self.cancel, (
                        "queued item started too early"
                    )
                    self.last_started.set()
                # Keep item zero blocked until the queued item starts. This
                # forces completion order to differ from submission order.
                await self.release.wait()
                if i == 0 and self.reconnect:
                    await self.last_started.wait()
                return f"DATA_{i}"
        if "CI_START_B" in users:
            return "CI_DONE_B"
        if "CI_STATUS_A" in users:
            assert self.reconnect and self.status is None
            if body["messages"][-1]["role"] != "tool":
                self.sent = time.monotonic()
                return {}  # orch_status, never another submission
            status = tool_result(body["messages"][-1]["content"], self.sent)
            (self.status,) = status["jobs"]
            return "CI_STATUS_DONE"
        assert "CI_START_A" in users
        tools = [m for m in body["messages"] if m["role"] == "tool"]
        if not tools:
            assert not self.start, "duplicate submission"
            self.sent = self.start = time.monotonic()
            return {"goal": TASKS[1]} if self.multiple else {"tasks": TASKS}
        receipt = tool_result(tools[-1]["content"], self.sent)
        if self.job is None:
            self.job = receipt["job_id"]
        assert receipt["job_id"] == self.job
        if receipt["state"] in ("running", "stopping"):
            if not self.release.is_set() and not self.one:
                assert receipt["active"] == CAP and receipt["total"] == len(TASKS)
            self.sent = time.monotonic()
            self.joins += 1
            assert self.joins <= 8
            return {"job_id": self.job}
        assert self.release.is_set(), "unexpected early terminal receipt"
        return "CI_DONE_A"

    async def respond(self, request):
        body = await request.json()
        stream = body.get("stream")
        try:
            result = await self.step(body)
        except Exception as exc:  # noqa: BLE001 - propagate to the test task via admissions()
            self.error = exc
            result = "CI_FAILED"
        msg = {"role": "assistant", "content": result}
        reason = "stop"
        if isinstance(result, dict):
            fn = {
                "name": "read_file" if "path" in result else "orch_execute",
                "arguments": json.dumps(result),
            }
            if not result:
                fn["name"] = "orch_status"
            elif "content" in result:
                fn["name"] = "write_file"
            call_id = f"call_{len(body['messages'])}" if result else "call_status"
            call = {"type": "function", "id": call_id, "function": fn}
            if stream:
                call["index"] = 0
            msg.update(content=None, tool_calls=[call])
            reason = "tool_calls"
        choice = {
            "index": 0,
            "delta" if stream else "message": msg,
            "finish_reason": reason,
        }
        data = {"id": "fixture", "choices": [choice]}
        if stream:
            return web.Response(
                text=f"data: {json.dumps(data)}\n\ndata: [DONE]\n\n",
                content_type="text/event-stream",
            )
        return web.json_response(data)


class WritingEndpoint(Endpoint):
    def __init__(self):
        super().__init__("multiple")
        self.drafts = {
            1: "Create left.txt with LEFT_V1",
            4: "Create right.txt with RIGHT_V1",
        }
        self.correction = "Feedback: read right.txt and replace its text with RIGHT_V2"

    async def check_writes(self, rpc, sid, admissions, work, team):
        routes = [entry["executor"] for entry in team]

        async def submit(label, indices, **args):
            self.request = {
                "targets": [routes[i] for i in indices],
                "read_only": False,
                **args,
            }
            self.receipt = None
            turn = await rpc(
                "prompt.submit",
                session_id=sid,
                input_id=label,
                text=args.get("goal", label),
            )
            assert turn["status"] == "queued"
            while not any(
                s == sid and rid == label and status == "terminal"
                for s, rid, status, _ in admissions()
            ):
                await asyncio.sleep(0.05)
            assert (sid, label, "terminal", "completed") in admissions()
            final = self.receipt
            assert final["ok"] and final["state"] == "complete", final
            assert final["completed"] == len(indices)
            results = final["results"]
            assert [r["route"]["executor"] for r in results] == [
                routes[i] for i in sorted(indices)
            ]
            assert [r["output"] for r in results] == [
                EXECUTORS[i] for i in sorted(indices)
            ]
            return final["job_id"]

        # Request in reverse order: assignments follow targets, results follow the team.
        first = await submit("CI_DRAFT", [4, 1], tasks=[self.drafts[4], self.drafts[1]])
        assert sorted(self.started) == [1, 4]
        left, right = work / "left.txt", work / "right.txt"
        assert left.read_bytes() == b"LEFT_V1" and right.read_bytes() == b"RIGHT_V1"
        stamp = left.stat().st_mtime_ns
        second = await submit("CI_REVISE", [4], goal=self.correction)
        assert second != first and self.started[2:] == [4]
        assert right.read_bytes() == b"RIGHT_V2"
        assert left.read_bytes() == b"LEFT_V1" and left.stat().st_mtime_ns == stamp
        assert (work / "probe.txt").read_bytes() == b"PROBE_CONTENT"

    async def step(self, body):
        messages = body["messages"]
        model = body["model"]
        if model == MODEL:
            if messages[-1]["role"] != "tool":
                self.sent = time.monotonic()
                return self.request
            receipt = tool_result(messages[-1]["content"], self.sent)
            assert "job_id" in receipt, receipt
            if self.receipt:
                assert receipt["job_id"] == self.receipt["job_id"]
            self.receipt = receipt
            if receipt["state"] == "running":
                self.sent = time.monotonic()
                self.joins += 1
                return {"job_id": receipt["job_id"]}
            return "CI_SAVED"

        i = EXECUTORS.index(model)
        users = str([m["content"] for m in messages if m["role"] == "user"])
        tools = [m for m in messages if m["role"] == "tool"]
        revision = "goal" in self.request
        expected = self.correction if revision else self.drafts[i]
        tasks = (*self.drafts.values(), self.correction)
        assert [t for t in tasks if t in users] == [expected]
        assert "write_file" in {t["function"]["name"] for t in body["tools"]}
        if not tools:
            self.started.append(i)
            if revision:
                assert i == 4
                return {"path": "right.txt"}
            if i == 1:
                return {"path": "left.txt", "content": "LEFT_V1"}
            return {"path": "right.txt", "content": "RIGHT_V1"}
        if revision and len(tools) == 1:
            assert "RIGHT_V1" in tools[0]["content"]
            return {"path": "right.txt", "content": "RIGHT_V2"}
        result = json.loads(tools[-1]["content"])
        assert result.get("bytes_written", 0) > 0, result
        return model


# Defense in depth for local runs outside the CI network namespace.
GUARD = """
import sys

def guard(event, args):
    if event == 'socket.getaddrinfo':
        host = args[0]
    elif event in ('socket.connect', 'socket.bind') and isinstance(args[1], tuple):
        host = args[1][0]
    else:
        return
    if host not in ('127.0.0.1', 'localhost', '::1'):
        raise PermissionError('loopback only')

sys.addaudithook(guard)
"""


def setup(tmp, home, url):
    plugin = home / "plugins/hermes-orchestrator"
    shutil.copytree("engine", plugin / "engine")
    for file in ("plugin.yaml", "__init__.py"):
        shutil.copy(file, plugin)
    (tmp / "sitecustomize.py").write_text(GUARD)
    (home / "models_dev_cache.json").write_text(
        json.dumps({"offline": {"id": "offline", "env": [], "models": {}}})
    )
    config = {
        "timeouts": {
            "tools": {"sequential_call": DEADLINE, "concurrent_batch": DEADLINE}
        },
        "gateway": {"multiplex_profiles": False, "managed_workers": False},
        "delegation": {"max_concurrent_children": CAP},
        "custom_providers": [
            {
                "name": "Fixture",
                "base_url": url,
                "api_key": "loopback-only",
                "models": {model: {} for model in [MODEL, *EXECUTORS]},
            }
        ],
        "agent": {"reasoning_effort": "high"},
        "model": {
            "provider": PROVIDER,
            "default": MODEL,
            "base_url": url,
            "context_length": 128000,
        },
        "plugins": {"enabled": ["hermes-orchestrator"], "isolation": "in_process"},
        "auxiliary": {"title_generation": {"enabled": False}},
        "platform_toolsets": {"cli": []},
    }
    (home / "config.yaml").write_text(json.dumps(config))


async def run(source, tmp, scenario):
    home, user, work = tmp / "s", tmp / "u", tmp / "w"
    for path in (home, user, work):
        path.mkdir(mode=0o700)
    assert len(os.fsencode(home / "gateway.sock")) <= 100, "Use a shorter TMPDIR"
    (work / "probe.txt").write_text("PROBE_CONTENT")
    peer = WritingEndpoint() if scenario == "targeted" else Endpoint(scenario)
    app = web.Application()
    app.router.add_post("/v1/chat/completions", peer.respond)
    server = web.AppRunner(app, shutdown_timeout=1)
    await server.setup()
    try:
        await web.TCPSite(server, "127.0.0.1", 0).start()
        setup(tmp, home, f"http://127.0.0.1:{server.addresses[0][1]}/v1")
        env = {
            "PATH": os.defpath,
            "LANG": "C.UTF-8",
            "HOME": str(user),
            "HERMES_HOME": str(home),
            "TMPDIR": str(tmp),
            "PYTHONPATH": os.pathsep.join([str(tmp), str(source)]),
            "PYTHONDONTWRITEBYTECODE": "1",
            "HERMES_DISABLE_LAZY_INSTALLS": "1",
        }
        child = await asyncio.create_subprocess_exec(
            sys.executable,
            "-B",
            "-m",
            "gateway.run",
            env=env,
            cwd=work,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.STDOUT,
        )
        try:
            async with asyncio.timeout(60):
                while child.returncode is None:
                    try:
                        desc = await control(home, "identify")
                    except (FileNotFoundError, ConnectionRefusedError):
                        desc = {}
                    if desc.get("state") == "ready":
                        break
                    await asyncio.sleep(0.1)
                else:
                    raise RuntimeError(f"Gateway exited ({child.returncode})")
            await asyncio.wait_for(check(home, work, desc, peer), timeout=90)
            return len(peer.started), peer.joins
        finally:
            peer.release.set()
            peer.last_started.set()
            if child.returncode is None:
                child.terminate()
                try:
                    await asyncio.wait_for(child.wait(), timeout=5)
                except TimeoutError:
                    child.kill()
                    await child.wait()
    finally:
        await server.cleanup()


if __name__ == "__main__":
    source = Path(os.environ["HERMES_SOURCE"])
    if (
        not __debug__
        or not source.is_absolute()
        or not (source / "gateway/run.py").is_file()
    ):
        sys.exit("Use an absolute HERMES_SOURCE checkout and Python without -O")
    if (source / ".env").exists():
        sys.exit("Use a disposable Hermes checkout without a .env file")
    for label in ("individual", "cancel", "reconnect", "multiple", "targeted"):
        start = time.monotonic()
        with tempfile.TemporaryDirectory(prefix="", dir=os.getenv("TMPDIR")) as folder:
            workers, joins = asyncio.run(run(source, Path(folder).resolve(), label))
        elapsed = time.monotonic() - start
        print(
            f"PASS gateway {label}: workers={workers}, joins={joins} ({elapsed:.1f}s)",
            flush=True,
        )

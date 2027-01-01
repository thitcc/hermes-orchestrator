"""Testes isolados: nenhum login, instalação ou execução do agy real."""

import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch


class ExecutorTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.project = self.root / "projeto autorizado"
        self.project.mkdir()
        env = patch.dict(os.environ, PATH=str(self.root))
        env.start()
        self.addCleanup(env.stop)

    def call(self, **kwargs):
        from engine.antigravity import execute

        params = {
            "goal": "Revise os arquivos.",
            "workdir": str(self.project),
            "effort": "high",
        }
        result = execute(**{**params, **kwargs})
        self.assertIsInstance(result, dict)
        self.assertIsInstance(result["ok"], bool)
        self.assertIsInstance(result["output"], str)
        self.assertIsInstance(result["error"], str)
        self.assertEqual(result, json.loads(json.dumps(result, allow_nan=False)))
        return result

    def test_invalid_input_before_launch(self):
        for field, cases in {
            "effort": ("max", "HIGH", "high ", "", None, 1, []),
            "goal": ("", "   ", "x\x00y", "x" * 65537, None, "\ud800"),
            "workdir": (
                "",
                ".",
                "/",
                str(self.root / "missing"),
                __file__,
                None,
                "a\0",
            ),
            "timeout": (0, -1, True, 1.2, 3601),
            "read_only": (0, 1, None, "true"),
            "cancel": (True, "yes"),
            "progress": (False, "print"),
        }.items():
            for value in cases:
                with self.subTest(field=field, value=str(value)[:25]):
                    self.assertEqual(
                        self.call(**{field: value})["code"], "invalid_" + field
                    )

    def test_read_only_uses_native_tools_and_scoped_denies(self):
        self.fixture()
        self.assertTrue(self.call(read_only=True)["ok"])
        args = self.calls()[-1][0]
        self.assertIn("view_file", args[1])
        self.assertIn("Revise os arquivos.", args[1])
        self.assertEqual(args.count("--settings"), 1)
        self.assertIn("--sandbox", args)
        self.assertIn("--no-server", args)
        settings = json.loads(args[args.index("--settings") + 1])
        self.assertEqual(settings.pop("agentMode"), "")
        self.assertEqual(set(settings), {"permissions"})
        self.assertEqual(set(settings["permissions"]), {"deny"})
        self.assertEqual(
            set(settings["permissions"]["deny"]),
            {"command(*)", "write_file(*)", "read_url(*)", "execute_url(*)", "mcp(*)"},
        )

    def test_edit_mode_limits_permissions_to_project_edits(self):
        self.fixture()
        self.assertTrue(self.call()["ok"])
        args = self.calls()[-1][0]
        settings = json.loads(args[args.index("--settings") + 1])
        self.assertEqual(settings.pop("agentMode"), "accept-edits")
        self.assertEqual(set(settings), {"permissions"})
        self.assertEqual(set(settings["permissions"]), {"deny"})
        self.assertEqual(
            set(settings["permissions"]["deny"]),
            {"command(*)", "read_url(*)", "execute_url(*)", "mcp(*)"},
        )
        self.fixture("edit_mode")
        self.assertEqual(self.call(read_only=True)["code"], "route_mismatch")

    def test_broken_frames_do_not_hide_exit_or_fallback(self):
        for case, code in [
            ("broken_cli", "cli_error"),
            ("broken_fallback", "route_mismatch"),
            ("broken_route", "route_mismatch"),
            ("broken_deny", "permission_denied"),
            ("stuck_after_denial", "permission_denied"),
            ("broken_stuck", "invalid_output"),
        ]:
            with self.subTest(case=case):
                self.fixture(case)
                r = self.call(timeout=3, read_only=True)
                assert r.get("code") == code and not r["output"], r

    def test_review_never_assumes_an_unknown_target_is_optional(self):
        self.fixture("review_optional")
        r = self.call(read_only=True)
        assert not r["ok"] and not r["output"] and r.get("review") == "Concluído."
        assert r["code"] == "review_required" and "private" not in str(r)
        assert self.call()["code"] == "tool_error"

    def test_only_confirmed_review_targets_allow_warnings(self):
        for case in ("review_optional", "review_dir"):
            self.fixture(case)
            r = self.call(read_only=True, required_files=["main.txt"])
            assert (
                r["ok"]
                and r["status"] == "completed_with_warnings"
                and r["output"] == "Concluído."
            )
            assert r["read_errors"] == (2 if case == "review_dir" else 1)
            assert r["warning"] and "private" not in str(r)
            assert r["diagnostics"] is False
        for case, code in [
            ("review_bad", "tool_error"),
            ("review_mixed", "tool_error"),
            ("review_outside", "tool_error"),
            ("review_denied", "permission_denied"),
            ("review_empty", "invalid_output"),
            ("review_failure", "task_failed"),
            ("review_fallback", "route_mismatch"),
            ("review_none", "tool_error"),
        ]:
            with self.subTest(case=case):
                self.fixture(case)
                r = self.call(read_only=True, required_files=["main.txt"])
                assert (
                    not r["ok"]
                    and r.get("code") == code
                    and not r["output"]
                    and "review" not in r
                )
        self.fixture("review_optional")
        r = self.call(read_only=True, required_files=["main.txt", "private.txt"])
        assert (
            r.get("code") == "tool_error"
            and "review" not in r
            and "private" not in str(r)
        )
        self.fixture("review_clean")
        r = self.call(read_only=True, required_files=["other.txt"])
        assert not r["ok"] and r["code"] == "review_required"
        assert self.call(required_files=["main.txt"])["code"] == "invalid_review"
        for group in [
            ["../other"],
            ["/absolute"],
            ["./foo"],
            [""],
            ["."],
            ["a//b"],
            ["*.txt"],
            ["C:/a.py"],
            ["file"] * 2,
            [],
            True,
        ]:
            assert (
                self.call(read_only=True, required_files=group)["code"]
                == "invalid_review"
            )

    def test_sanitized_review_diagnostics(self):
        for case, category, recoverable in [
            ("review_optional", "exploratory_read", True),
            ("review_mixed", "tool_failure", False),
            ("review_none", "no_confirmed_reads", False),
            ("review_clean", "unconfirmed_target", False),
        ]:
            with self.subTest(case=case):
                self.fixture(case)
                r = self.call(
                    read_only=True,
                    required_files=[
                        "other.txt" if case == "review_clean" else "main.txt"
                    ],
                )
                assert r.get("read_diagnostics") == {
                    "category": category,
                    "recoverable": recoverable,
                    "exploratory_errors": int(case != "review_clean"),
                    "unconfirmed_targets": int(case in ("review_clean", "review_none")),
                }
                assert "private" not in str(r) and "main.txt" not in str(r)

    def test_contradictory_reads_never_return_content(self):
        for case in ("review_conflict", "review_after_done"):
            with self.subTest(case=case):
                self.fixture(case)
                r = self.call(read_only=True, required_files=["main.txt"])
                assert (
                    not r["ok"]
                    and r.get("code") == "tool_error"
                    and "review" not in r
                    and not r["output"]
                )

    def test_reject_nonfile_targets_before_launch(self):
        (self.project / "folder").mkdir()
        (self.project / "link").symlink_to(self.root)
        for path in ("folder", "link/file"):
            r = self.call(read_only=True, required_files=[path])
            assert r.get("code") == "invalid_review"

    def test_soft_tool_error(self):
        self.fixture("tool_error")
        assert self.call().get("code") == "tool_error"

    def test_live_init(self):
        self.fixture("live_init")
        self.assertTrue(self.call()["ok"])

    def test_large_valid_stream(self):
        self.fixture("many")
        self.assertTrue(self.call()["ok"])

    def test_review_activity_sanitized_and_separate_from_tool_result(self):
        from engine.jobs import Supervisor

        self.fixture("review_extra")
        pool = Supervisor(self.root / "receipts")

        def worker(i, cancel, progress):
            return self.call(
                read_only=True,
                required_files=["main.txt"],
                progress=progress,
                cancel=cancel,
            )

        job = pool.submit("chat", "id", 1, 1, worker)
        assert pool.get("chat", job, 3)["ok"]
        detail = pool.detail("chat", job, 0)
        stages = [e["stage"] for e in detail["events"]]
        assert (
            "CLI initialized" in stages
            and "File read" in stages
            and "Exploratory read failed" in stages
        )
        assert (
            "private" not in str(detail)
            and "privado" not in str(detail)
            and "main.txt" not in str(detail)
        )
        assert pool.activity("chat")["jobs"][0]["items"][0]["state"] == "warning"

    def test_no_model_override(self):
        with self.assertRaises(TypeError):
            self.call(model="gemini-4-carbon")

    def fixture(self, scenario="ok"):
        # Executável temporário de teste, nunca distribuído no PATH real.
        script = self.root / "agy"
        script.write_text(
            f"#!{sys.executable} -I\nscenario={scenario!r}\n"
            + r"""
import json, os, sys, time
args = sys.argv[1:]
with open('calls', 'a') as f:
    print(json.dumps([args, sorted(os.environ), os.getcwd()]), file=f)
if scenario == 'hang_login' and args[0] == 'login': time.sleep(12)
if scenario == 'hang_catalog' and args[0] == 'models': time.sleep(12)
if scenario == 'headless' and os.environ.get('AGY_CLI_FORCE_FILE_TOKEN_STORAGE') != '1':
    print('keyring fallback; not signed in', file=sys.stderr)
    sys.exit(1)
if args == ['login', '--status']:
    sys.exit(int(scenario == 'auth'))
if args == ['models']:
    if scenario == 'models':
        print('gemini-4-neon-high-custom Gemini Neon (High)')
    else:
        for level in ('low', 'medium', 'high', 'xhigh'):
            print('gemini-4-neon-' + level, 'Gemini Neon')
    sys.exit(0)
model = args[args.index('--model') + 1]
mode = json.loads(args[args.index('--settings') + 1])['agentMode']
init = dict(model=model, cwd=os.getcwd(), permission_mode=mode or 'request-review')
if scenario == 'live_init': init['permission_mode'] = 'request-review'
if scenario == 'edit_mode': init['permission_mode'] = 'accept-edits'
result = dict(status='SUCCESS', response='Concluído.')
if scenario in ('fallback', 'slow_fallback'): init['model'] = 'gemini-4-carbon-high'
if scenario == 'fallback_flag': result['fallback'] = True
if scenario == 'fallback_warning': print('Falling back to another model', file=sys.stderr)
if scenario == 'duplicate':
    print('{"event":"init","init":{"model":"other",' + json.dumps(init)[1:] + '}')
if scenario == 'timeout_child':
    import subprocess
    subprocess.Popen([sys.executable, '-I', '-c', 'import time;time.sleep(12)'])
    sys.exit(0)
if scenario == 'reported': result['model'] = 'gemini-4-neon-low'
if scenario == 'permissions': init['permission_mode'] = 'always-proceed'
if scenario == 'effort': result['effort'] = 'low'
if scenario == 'missing': del init['model']
if scenario == 'cwd': init['cwd'] = '/'
if scenario == 'timeout': time.sleep(12)
if scenario == 'noise': print('x' * 3000000, file=sys.stderr)
if scenario == 'overflow': print('x' * 3000000)
if scenario == 'error': result['status'] = 'ERROR'
if scenario.startswith('denied'):
    result['denied_actions'] = [{'action': 'command(secret-command)', 'display_name': 'Bash'}]
    result['response'] = 'private partial output' if scenario == 'denied_partial' else ''
    if scenario == 'denied_unknown':
        result['denied_actions'] = [{'action': 'secret-command', 'display_name': 'private-tool'}]
    if scenario == 'denied_route': result['model'] = 'wrong'
if scenario == 'empty': result['response'] = ''
if scenario == 'no_denials': result['denied_actions'] = []
if scenario == 'bad_denials': result['denied_actions'] = 'not a list'
if scenario == 'malformed': print('not-json')
if scenario.startswith('broken_'):
    print('not-json',flush=True)
    if scenario=='broken_fallback': print('falling back to another model',file=sys.stderr)
    if scenario in ('broken_cli','broken_fallback'):sys.exit(2)
    if scenario=='broken_route':result['fallback']=True
    if scenario=='broken_deny':result['denied_actions']=[{}]
    if scenario=='broken_stuck':time.sleep(12)
if scenario == 'notice': print('permission denied: segredo', file=sys.stderr)
if scenario != 'duplicate': print(json.dumps(dict(event='init', init=init)), flush=True)
if scenario == 'slow_fallback': time.sleep(12)
if scenario=='stuck_after_denial':
    print('not-json')
    result['denied_actions']=[{}]
if scenario in ('timeout_work', 'long_run'):
    print(json.dumps(dict(event='step_update',step_update={'tool_name':'private','state':'ACTIVE'})),flush=True)
    if scenario == 'timeout_work': time.sleep(12)
if scenario.startswith('review_'):
    def step(name, path, error=None):
        info=dict(name=name,parameters={'Path':os.path.join(os.getcwd(),path)})
        if error:info['error']={'type':'TOOL_ERROR','message':error}
        else:info['output']='1 lines, 10 bytes'
        print(json.dumps(dict(event='step_update',step_update={'tool_name':name,'state':'ERROR' if error else 'DONE','tool_info':info})))
    if scenario not in ('review_none','review_conflict'):step('read_file','main.txt')
    if scenario in ('review_conflict','review_after_done'):
        info=dict(name='read_file',parameters={'Path':os.path.join(os.getcwd(),'main.txt')},error={'type':'TOOL_ERROR','message':'file does not exist'})
        print(json.dumps(dict(event='step_update',step_update={'tool_name':'read_file','state':'DONE','tool_info':info})))
    if scenario not in ('review_clean','review_conflict'):step('read_file','private.txt','file does not exist')
    if scenario=='review_bad':step('read_file','file','permission denied')
    if scenario=='review_dir':step('read_file','folder','path is a directory, not a file')
    if scenario=='review_outside':step('read_file','../outside','file does not exist')
    if scenario=='review_mixed':step('write_file','file','file does not exist')
    if scenario=='review_denied':result['denied_actions']=[{}]
    if scenario=='review_empty':result['response']=''
    if scenario=='review_failure':result['status']='ERROR'
    if scenario=='review_fallback':result['fallback']=True
if scenario=='tool_error':print(json.dumps(dict(event='step_update',step_update={'tool_name':'run_command','state':'ERROR'})))
if scenario == 'many':
    for _ in range(400):print(json.dumps(dict(event='step_update',step_update={'details':'x'*4096})))
print(json.dumps(dict(event='step_update', step_update={'tool_info': 'privado'})))
print(json.dumps(dict(event='result', result=result)), flush=True)
if scenario=='stuck_after_denial': time.sleep(12)
if scenario == 'hang_exit':
    os.close(1)
    os.close(2)
    open('closed', 'w').close()
    time.sleep(12)
sys.exit(int(scenario in ('nonzero', 'denied_nonzero')))
"""
        )
        script.chmod(0o700)

    def calls(self):
        return [
            json.loads(row) for row in (self.project / "calls").read_text().splitlines()
        ]

    def test_one_whole_task_per_effort(self):
        self.fixture()
        goal = 'Teste; $(touch vazou)\n"--model outro" ç'
        for level in ("low", "medium", "high", "xhigh"):
            with patch.dict(
                os.environ, GEMINI_API_KEY="x", GOOGLE_API_KEY="x", PRIVATE_TOKEN="x"
            ):
                result = self.call(goal=goal, effort=level)
            self.assertTrue(result["ok"], result)
            self.assertEqual(result["output"], "Concluído.")
            slug = "gemini-4-neon-" + level
            self.assertEqual(result["model"], slug)
            args = self.calls()[-1][0]
            self.assertEqual(
                args,
                [
                    "-p",
                    goal,
                    "--model",
                    slug,
                    "--output-format",
                    "stream-json",
                    "--print-timeout",
                    "0s",
                    "--settings",
                    args[args.index("--settings") + 1],
                    "--disable-slash-commands",
                    "--sandbox",
                    "--no-server",
                ],
            )
        self.assertFalse((self.project / "vazou").exists())
        self.assertEqual(len(self.calls()), 12)
        for args, keys, cwd in self.calls():
            self.assertEqual(cwd, str(self.project))
            self.assertLessEqual(set(keys), {"HOME", "LANG", "PATH", "LC_CTYPE"})

    def test_cli_budget_excludes_preflight_and_shutdown_margin(self):
        from engine import antigravity

        self.fixture()
        elapsed = 0

        def progress(stage, updates):
            nonlocal elapsed
            if stage == "catalog":
                elapsed += 15

        with patch.object(antigravity, "time", wraps=time) as clock:
            clock.monotonic.side_effect = lambda: time.monotonic() + elapsed
            self.assertTrue(self.call(timeout=60, progress=progress)["ok"])
        args = self.calls()[-1][0]
        duration = args[args.index("--print-timeout") + 1]
        self.assertRegex(duration, r"^[1-9]\d*s$")
        self.assertLess(int(duration[:-1]), 45)

    def test_supervised_progress_rearms_idle_timeout(self):
        from engine import antigravity

        self.fixture("long_run")
        events = []
        elapsed = 0

        def progress(stage, updates):
            nonlocal elapsed
            events.append((stage, updates))
            if stage == "execution":
                elapsed += 1100

        with patch.object(antigravity, "time", wraps=time) as clock:
            clock.monotonic.side_effect = lambda: time.monotonic() + elapsed
            self.assertTrue(self.call(timeout=None, progress=progress)["ok"])
        self.assertEqual(
            events,
            [
                ("login", 0),
                ("catalog", 0),
                ("init", 0),
                ("execution", 0),
                ("execution", 1),
                ("execution", 2),
                ("exit", 2),
            ],
        )

    def test_supervised_watchdogs_bound_each_stage(self):
        from engine import antigravity

        for scenario, stage in [
            ("hang_login", "login"),
            ("hang_catalog", "catalog"),
            ("timeout", "init"),
            ("timeout_work", "execution"),
            ("hang_exit", "exit"),
        ]:
            with self.subTest(stage=stage):
                self.fixture(scenario)
                with patch.dict(antigravity._STAGE_TIMEOUTS, {stage: 0.25}):
                    r = self.call()
                self.assertEqual(r["code"], "timeout")
                self.assertEqual(r["stage"], stage)
                self.assertNotIn("None", str(r))
                self.assertNotIn("private", str(r))

    def test_stop_after_cli_exit_does_not_relabel_a_finished_task(self):
        import subprocess

        self.fixture()
        cancel = threading.Event()
        wait = subprocess.Popen.wait

        def stop_after_exit(proc, *args, **kwargs):
            status = wait(proc, *args, **kwargs)
            if "-p" in proc.args:
                cancel.set()
            return status

        with patch.object(subprocess.Popen, "wait", stop_after_exit):
            result = self.call(cancel=cancel)
        assert cancel.is_set() and result["ok"] and result["output"] == "Concluído."

    def test_cancel_before_launch_and_between_stages(self):
        self.fixture()
        cancel = threading.Event()
        cancel.set()
        self.assertEqual(self.call(cancel=cancel)["code"], "cancelled")
        self.assertFalse((self.project / "calls").exists())
        cancel.clear()

        def stop(stage, updates):
            if stage == "init":
                cancel.set()

        r = self.call(cancel=cancel, progress=stop)
        self.assertEqual(r["code"], "cancelled")
        self.assertEqual([args[0] for args, *_ in self.calls()], ["login", "models"])

    def test_cancel_during_silent_stages_and_after_pipe_eof(self):
        for scenario, stage, marker in [
            ("hang_login", "login", '"login"'),
            ("hang_catalog", "catalog", '"models"'),
            ("timeout", "init", '"-p"'),
            ("hang_exit", "exit", None),
        ]:
            with self.subTest(stage=stage):
                self.fixture(scenario)
                cancel = threading.Event()
                calls = self.project / "calls"
                calls.unlink(missing_ok=True)

                def stop(cancel=cancel, marker=marker, calls=calls):
                    while not cancel.wait(0.01):
                        if marker is None:
                            ready = (self.project / "closed").exists()
                        else:
                            ready = calls.exists() and marker in calls.read_text()
                        if ready:
                            cancel.set()

                thread = threading.Thread(target=stop)
                thread.start()
                try:
                    r = self.call(timeout=3, cancel=cancel)
                finally:
                    cancel.set()
                    thread.join()
                self.assertEqual(r["code"], "cancelled")
                self.assertEqual(r["stage"], stage)
                self.assertEqual(r["output"], "")

    def test_cancel_during_step_and_ignore_broken_observer(self):
        self.fixture("timeout_work")
        cancel = threading.Event()

        def stop(stage, updates):
            if updates == 1:
                cancel.set()

        with patch("os.killpg", wraps=os.killpg) as kill:
            r = self.call(timeout=3, cancel=cancel, progress=stop)
        self.assertEqual(r["code"], "cancelled")
        self.assertEqual(r["stage"], "execution")
        self.assertEqual(r["step_updates"], 1)
        self.assertNotIn("private", str(r))
        pid = kill.call_args.args[0]
        with self.assertRaises(ChildProcessError):
            os.waitpid(pid, os.WNOHANG)

        def broken(stage, updates):
            raise RuntimeError("private")

        self.fixture()
        self.assertTrue(self.call(progress=broken)["ok"])

    def test_headless_same_store_for_catalog_and_task(self):
        self.fixture("headless")
        with patch.dict(os.environ, SSH_CONNECTION="private", GOOGLE_API_KEY="private"):
            result = self.call(effort="xhigh")
        self.assertTrue(result["ok"], result)
        calls = self.calls()
        self.assertEqual(
            [args[0] for args, *_ in calls], ["login", "login", "models", "-p"]
        )
        for i, (_, keys, _) in enumerate(calls):
            self.assertEqual("AGY_CLI_FORCE_FILE_TOKEN_STORAGE" in keys, i > 0)
            self.assertFalse({"SSH_CONNECTION", "GOOGLE_API_KEY"}.intersection(keys))

    def test_multiple_preflight_is_metadata_only_and_execution_rechecks(self):
        from engine.antigravity import preflight

        self.fixture("headless")
        with patch.dict(os.environ, SSH_CONNECTION="private", GOOGLE_API_KEY="private"):
            assert preflight(str(self.project), "high") is None
        calls = self.calls()
        assert [args for args, *_ in calls] == [
            ["login", "--status"],
            ["login", "--status"],
            ["models"],
        ]
        for index, (_, keys, cwd) in enumerate(calls):
            assert cwd == str(self.project)
            assert ("AGY_CLI_FORCE_FILE_TOKEN_STORAGE" in keys) == (index > 0)
            assert not {"SSH_CONNECTION", "GOOGLE_API_KEY"}.intersection(keys)

        self.fixture("models")
        assert self.call(read_only=True)["code"] == "model_unavailable"
        assert [args for args, *_ in self.calls()[3:]] == [
            ["login", "--status"],
            ["models"],
        ]

    def test_multiple_preflight_validates_project_and_effort_before_launch(self):
        from engine.antigravity import preflight

        cwd = str(self.project)
        assert preflight(cwd, "high") == "Cannot find agy outside the project."
        self.fixture()
        link = self.root / "link"
        link.symlink_to(self.project)
        assert preflight(str(link), "high")
        assert preflight(cwd, "unsupported")
        (self.project / "agy").symlink_to(self.root / "agy")
        with patch.dict(os.environ, PATH=cwd):
            assert preflight(cwd, "high") == "Cannot find agy outside the project."
        assert not (self.project / "calls").exists()

    def test_multiple_preflight_metadata_refusals_are_bounded_and_safe(self):
        from engine import antigravity

        cwd = str(self.project)
        for case in ("auth", "models", "hang_catalog"):
            with self.subTest(case=case):
                self.fixture(case)
                with patch.dict(antigravity._STAGE_TIMEOUTS, {"catalog": 0.25}):
                    error = antigravity.preflight(cwd, "high")
                assert error and cwd not in error
        assert all(args[0] in ("login", "models") for args, *_ in self.calls())
        with patch.object(antigravity, "_run", side_effect=OSError("private")):
            error = antigravity.preflight(cwd, "high")
        assert error and "private" not in error

    def test_preflight_blocks_prompt(self):
        for scenario, code in [("auth", "auth"), ("models", "model_unavailable")]:
            with self.subTest(scenario=scenario):
                self.fixture(scenario)
                self.assertEqual(self.call()["code"], code)
        self.assertEqual(
            [args for args, *_ in self.calls()],
            [["login", "--status"], ["login", "--status"], ["models"]],
        )

    def test_rejects_unverified_or_different_route(self):
        for scenario in (
            "permissions",
            "cwd",
            "missing",
            "fallback",
            "reported",
            "effort",
            "fallback_flag",
            "fallback_warning",
            "slow_fallback",
        ):
            with self.subTest(scenario=scenario):
                self.fixture(scenario)
                result = self.call(timeout=1)
                self.assertFalse(result["ok"])
                self.assertEqual(result["code"], "route_mismatch")
                self.assertEqual(result["output"], "")

    def test_permission_denials_are_not_success_or_malformed_json(self):
        for scenario in (
            "denied",
            "denied_partial",
            "denied_unknown",
            "denied_nonzero",
        ):
            with self.subTest(scenario=scenario):
                self.fixture(scenario)
                result = self.call()
                self.assertFalse(result["ok"])
                self.assertEqual(result["code"], "permission_denied")
                self.assertEqual(result["output"], "")
                self.assertNotIn("secret-command", str(result))
                self.assertNotIn("private", str(result))
                if scenario != "denied_unknown":
                    self.assertIn("Bash", result["error"])
        self.assertEqual(sum(args[0] == "-p" for args, *_ in self.calls()), 4)
        self.fixture("no_denials")
        self.assertTrue(self.call()["ok"])

    def test_cli_failures_and_resource_limits(self):
        for scenario, code in [
            ("malformed", "invalid_output"),
            ("bad_denials", "invalid_output"),
            ("empty", "invalid_output"),
            ("denied_route", "route_mismatch"),
            ("nonzero", "cli_error"),
            ("error", "task_failed"),
            ("overflow", "output_limit"),
            ("noise", "output_limit"),
            ("timeout", "timeout"),
            ("timeout_child", "timeout"),
            ("duplicate", "invalid_output"),
        ]:
            with self.subTest(scenario=scenario):
                self.fixture(scenario)
                result = self.call(timeout=1)
                self.assertFalse(result["ok"])
                self.assertEqual(result["code"], code)
                self.assertEqual(result["output"], "")

    def test_timeout_reports_only_safe_progress(self):
        for scenario, stage, steps in [
            ("timeout", "init", 0),
            ("timeout_work", "execution", 1),
        ]:
            with self.subTest(stage=stage):
                self.fixture(scenario)
                r = self.call(timeout=1)
                self.assertEqual(r["code"], "timeout")
                self.assertEqual(r["stage"], stage)
                self.assertEqual(r["step_updates"], steps)
                self.assertIn("1s", r["error"])
                self.assertNotIn("private", str(r))
        from engine import antigravity

        with patch.object(antigravity, "_run", side_effect=TimeoutError):
            self.assertEqual(self.call()["stage"], "login")
        with patch.object(
            antigravity, "_run", side_effect=[(0, "", False), TimeoutError]
        ):
            self.assertEqual(self.call()["stage"], "catalog")

    def test_diagnostics_not_passed_to_caller(self):
        self.fixture("notice")
        result = self.call()
        self.assertTrue(result["diagnostics"])
        self.assertIn("permiss", result.get("warning", ""))
        self.assertNotIn("segredo", str(result))
        self.assertNotIn("privado", str(result))

    def test_no_workspace_executable_or_indirect_cwd(self):
        self.fixture()
        (self.root / "link").symlink_to(self.project)
        self.assertEqual(
            self.call(workdir=str(self.root / "link"))["code"], "invalid_workdir"
        )
        (self.root / "agy").rename(self.project / "agy")
        with patch.dict(os.environ, PATH=str(self.project)):
            self.assertEqual(self.call()["code"], "cli_missing")
        self.assertFalse((self.project / "calls").exists())

    def test_no_project_symlink_as_cli(self):
        self.fixture()
        (self.project / "agy").symlink_to(self.root / "agy")
        with patch.dict(os.environ, PATH=str(self.project)):
            self.assertEqual(self.call().get("code"), "cli_missing")
        self.assertFalse((self.project / "calls").exists())

    def test_missing_cli_no_fallback(self):
        result = self.call()
        self.assertFalse(result["ok"])
        self.assertIn("agy", result["error"])
        self.assertEqual(result["code"], "cli_missing")
        self.assertEqual(result["output"], "")

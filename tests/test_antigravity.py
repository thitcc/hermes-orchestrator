"""Testes isolados: nenhum login, instalação ou execução do agy real."""

import json
import os
import sys
import tempfile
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
            "timeout": (0, -1, True, 1.2, 3601, None),
            "read_only": (0, 1, None, "true"),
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
        self.assertTrue(self.call()["ok"])
        normal = self.calls()[-1][0]
        self.assertEqual(
            json.loads(normal[normal.index("--settings") + 1]), {"agentMode": ""}
        )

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
init = dict(model=model, cwd=os.getcwd(), permission_mode='request-review')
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
if scenario == 'notice': print('permission denied: segredo', file=sys.stderr)
if scenario != 'duplicate': print(json.dumps(dict(event='init', init=init)), flush=True)
if scenario == 'slow_fallback': time.sleep(12)
if scenario == 'timeout_work':
    print(json.dumps(dict(event='step_update',step_update={'tool_name':'private','state':'ACTIVE'})),flush=True)
    time.sleep(12)
print(json.dumps(dict(event='step_update', step_update={'tool_info': 'privado'})))
print(json.dumps(dict(event='result', result=result)))
sys.exit(int(scenario == 'nonzero'))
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
            self.assertEqual(
                self.calls()[-1][0],
                [
                    "-p",
                    goal,
                    "--model",
                    slug,
                    "--output-format",
                    "stream-json",
                    "--print-timeout",
                    "300s",
                    "--settings",
                    '{"agentMode":""}',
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
        for scenario in ("denied", "denied_partial", "denied_unknown"):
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
        self.assertEqual(sum(args[0] == "-p" for args, *_ in self.calls()), 3)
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

"""Tests for usage parsing, eligibility and process timeout without providers."""

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import signal
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))


def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


PAIR = load("pair", "eval-pair.py")
REPORT = load("report", "evaluation_report.py")
from evaluation_process import executable, private_directory, private_output_file


class EvaluationTests(unittest.TestCase):
    def test_turn_usage_ignores_snapshots_and_replays(self):
        events = [{"type": "usage.snapshot", "usage": {"input_tokens": 999}},
                  {"type": "turn.completed", "id": "one", "usage": {"input_tokens": 100, "cached_input_tokens": 40, "output_tokens": 10}},
                  {"type": "turn.completed", "id": "two", "usage": {"input_tokens": 50, "cached_input_tokens": 10, "output_tokens": 5}}]
        events.append(events[1])
        parsed = PAIR.parse_usage("codex", "\n".join(json.dumps(item) for item in events))
        self.assertEqual(parsed["usage"]["input_total"], 150)
        self.assertEqual(parsed["usage"]["input_uncached"], 100)
        self.assertEqual(parsed["usage"]["total"], 165)
        self.assertIsNone(parsed["usage"]["reasoning"])

    def test_missing_usage_is_unknown(self):
        parsed = PAIR.parse_usage("codex", '{"type":"turn.completed"}')
        self.assertIsNone(parsed["usage"]["total"])
        self.assertEqual(parsed["observed_models"], [])

    def test_partial_failure_retains_usage(self):
        events = [{"type": "turn.completed", "usage": {"input_tokens": 5, "cached_input_tokens": 0, "output_tokens": 2}},
                  {"type": "turn.failed"}]
        parsed = PAIR.parse_usage("codex", "\n".join(json.dumps(item) for item in events))
        self.assertTrue(parsed["client_reported_failure"])
        self.assertEqual(parsed["usage"]["total"], 7)

    def test_claude_cache_is_not_double_counted_with_modelusage(self):
        result = {"usage": {"input_tokens": 10, "cache_read_input_tokens": 50,
                            "cache_creation_input_tokens": 20, "output_tokens": 5},
                  "modelUsage": {"exact-model": {"inputTokens": 999}}}
        parsed = PAIR.parse_usage("claude", json.dumps(result))
        self.assertEqual(parsed["usage"]["total"], 85)
        self.assertEqual(parsed["observed_models"], ["exact-model"])

    def test_invalid_shape_and_cache(self):
        with self.assertRaises(ValueError):
            PAIR.parse_usage("claude", "[]")
        with self.assertRaises(ValueError):
            PAIR.parse_usage("codex", '{"type":"turn.completed","usage":{"input_tokens":1,"cached_input_tokens":2}}')

    def test_pending_quality_prevents_percentage(self):
        before = {"host": "codex", "scope": "text-instructions", "client_version": "1",
                  "model_requested": "exact-model", "effort_requested": "medium", "prompt_sha256": "prompt",
                  "observed_models": ["exact-model"], "status": "completed", "usage": {"total": 100},
                  "text_scope_confirmed": True,
                  "answer_sha256": "answer-before"}
        after = {**before, "usage": {"total": 80}, "answer_sha256": "answer-after"}
        pending = REPORT.comparison(before, after)
        self.assertFalse(pending["eligible"])
        self.assertIsNone(pending["token_reduction_percent"])
        review = {"status": "passed", "before_answer_sha256": "answer-before", "after_answer_sha256": "answer-after"}
        self.assertEqual(REPORT.comparison(before, after, review)["token_reduction_percent"], 20)
        after["observed_models"] = []
        self.assertFalse(REPORT.comparison(before, after, review)["eligible"])

    def test_web_search_and_unknown_item_block_text_comparison(self):
        base = {"host": "codex", "scope": "text-instructions", "client_version": "1",
                "model_requested": "exact", "effort_requested": "medium", "prompt_sha256": "prompt",
                "status": "completed", "answer_sha256": "answer"}
        review = {"status": "passed", "before_answer_sha256": "answer", "after_answer_sha256": "answer"}
        for kind, eligible in (("web_search", False), ("new_unknown_item", False), ("agent_message", True), ("reasoning", True)):
            events = [{"type": "thread.started", "model": "exact"},
                      {"type": "item.completed", "item": {"type": kind}},
                      {"type": "turn.completed", "usage": {"input_tokens": 10, "cached_input_tokens": 0, "output_tokens": 2}}]
            metrics = {**base, **PAIR.parse_usage("codex", "\n".join(json.dumps(item) for item in events))}
            self.assertEqual(REPORT.comparison(metrics, metrics, review)["eligible"], eligible)

    def test_timeout_terminates_descendants(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            pid = root / "child.pid"
            code = ("import subprocess,sys,time; "
                    "p=subprocess.Popen([sys.executable,'-c','import time; time.sleep(60)']); "
                    f"open({str(pid)!r},'w').write(str(p.pid)); time.sleep(60)")
            status, timed_out = PAIR.run_process([sys.executable, "-c", code], os.environ.copy(), root,
                                                root / "out", root / "err", 2 if os.name == "nt" else 0.3)
            self.assertTrue(timed_out)
            self.assertNotEqual(status, 0)
            child = int(pid.read_text())
            if os.name == "nt":
                import ctypes
                kernel = ctypes.WinDLL("kernel32", use_last_error=True)
                kernel.OpenProcess.restype = ctypes.c_void_p
                kernel.WaitForSingleObject.argtypes = (ctypes.c_void_p, ctypes.c_uint32)
                kernel.CloseHandle.argtypes = (ctypes.c_void_p,)
                handle = kernel.OpenProcess(0x00100000, False, child)
                if handle:
                    try:
                        self.assertEqual(kernel.WaitForSingleObject(handle, 3000), 0)
                    finally:
                        kernel.CloseHandle(handle)
            else:
                state = subprocess.run(["ps", "-o", "stat=", "-p", str(child)], capture_output=True, text=True)
                self.assertTrue(not state.stdout.strip() or state.stdout.strip().startswith("Z"))

    @unittest.skipUnless(os.name == "nt", "Windows DACL validation")
    def test_private_output_rejects_permissive_existing_permissions(self):
        from windows_security import private_windows_acl, set_windows_acl, windows_acl
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "with spaces"
            private_directory(output)
            self.assertEqual(windows_acl(output), private_windows_acl(directory=True))
            private_directory(output, exist_ok=True)
            file = output / "private.txt"
            private_output_file(file)
            self.assertEqual(windows_acl(file), private_windows_acl())
            file.write_text("fixture", encoding="utf-8")
            permissive = private_windows_acl() + "(A;;FR;;;WD)"
            set_windows_acl(file, permissive)
            with self.assertRaises(OSError):
                private_output_file(file)
            self.assertEqual(file.read_text(encoding="utf-8"), "fixture")

    @unittest.skipUnless(os.name == "nt", "Windows managed launchers")
    def test_managed_launchers_resolve_only_verified_native_runtime(self):
        installer_module = load("installer_fixture", "cheapskate.py")
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary).resolve()
            installer = installer_module.Installer(home)
            installer.prepare_state()
            rtk = installer.runtime_tool("rtk")
            codegraph = installer.runtime_tool("codegraph")
            rtk.parent.mkdir(parents=True)
            codegraph.parent.mkdir(parents=True)
            rtk.touch()
            codegraph.touch()
            node = codegraph.parent.parent / "node.exe"
            node.touch()
            script = codegraph.parent.parent / "lib/dist/bin/codegraph.js"
            script.parent.mkdir(parents=True)
            script.touch()
            launchers = {name: home / ".local/bin" / f"{name}.cmd" for name in ("rtk", "codegraph")}
            tools = {"rtk": str(rtk), "codegraph": str(codegraph)}
            desired = {}
            for name, path in launchers.items():
                command = installer_module.tool_command(tools[name])
                content = installer_module.windows_launcher(" ".join('"' + arg.replace("%", "%%") + '"' for arg in command))
                desired[str(path)] = installer_module.file_state(content, 0o700)
            installer.apply(desired, True, tools)
            env = {**os.environ, "PATH": str(launchers["rtk"].parent)}
            with patch.object(Path, "home", return_value=home), patch.object(
                    shutil, "which", side_effect=lambda name, path=None: str(launchers[name])):
                self.assertEqual(executable(["rtk", "git", "status"], env),
                                 [str(rtk), "git", "status"])
                self.assertEqual(executable(["codegraph", "serve", "--mcp"], env),
                                 [str(node), "--liftoff-only", "--disable-warning=ExperimentalWarning",
                                  str(script), "serve", "--mcp"])
                launchers["rtk"].write_text("modified", encoding="utf-8")
                with self.assertRaises(OSError):
                    executable(["rtk"], env)

    def test_cap_before_any_inference(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "runs"
            result = subprocess.run([sys.executable, str(ROOT / "scripts/eval-suite.py"),
                                     "--run", "--max-calls", "1", "--output-dir", str(output)],
                                    capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("exceeds cap", result.stderr)
            self.assertFalse(output.exists())

    def test_failed_client_does_not_stop_other_host(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            scripts = root / "scripts"
            scripts.mkdir()
            for name in ("eval-suite.py", "eval-pair.py", "evaluation_report.py", "evaluation_process.py", "eval-instructions.sh", "eval-claude-instructions.sh"):
                shutil.copyfile(ROOT / "scripts" / name, scripts / name)
            if os.name == "nt":
                shutil.copyfile(ROOT / "scripts/windows_security.py", scripts / "windows_security.py")
            (root / "evals").mkdir()
            prompt = 'synthetic " & echo SECRET | %PATH% ^ !'
            (root / "evals/synthetic.jsonl").write_text(
                json.dumps({"id": "sample", "prompt": prompt}) + "\n", encoding="utf-8")
            before = root / "evals/baseline/codex/AGENTS.md"
            before.parent.mkdir(parents=True)
            before.write_text("baseline")
            after = root / "codex/AGENTS.md"
            after.parent.mkdir()
            after.write_text("candidate")
            (root / "codex/cheapskate-workflow.md").write_text("detailed guide", encoding="utf-8")
            for directory in (root / "shared", root / "evals/baseline/shared"):
                directory.mkdir(parents=True)
                for name in ("conversation", "code"):
                    (directory / f"{name}-guidelines.md").write_text("fixture")
            fake = root / "bin"
            fake.mkdir()
            codex = fake / "codex"
            codex.write_text(f'#!{sys.executable}\n' +
                'import os,sys,json,pathlib\n'
                'if "--version" in sys.argv: print("fake 1.0.0")\n'
                'else:\n'
                f' assert sys.argv[-1] == {prompt!r}\n'
                ' home = pathlib.Path(os.environ["CODEX_HOME"])\n'
                ' guide = home / "cheapskate-workflow.md"\n'
                ' if (home / "AGENTS.md").read_text(encoding="utf-8") == "candidate":\n'
                '  assert guide.read_text(encoding="utf-8") == "detailed guide"\n'
                ' else:\n'
                '  assert not guide.exists()\n'
                ' pathlib.Path(sys.argv[sys.argv.index("--output-last-message")+1]).write_text("answer")\n'
                ' print(json.dumps({"type":"turn.completed","usage":{"input_tokens":10,"cached_input_tokens":0,"output_tokens":2}}))\n')
            claude = fake / "claude"
            claude.write_text(f'#!{sys.executable}\n' +
                'import sys,json\n'
                'if "--version" in sys.argv: print("fake 1.0.0")\n'
                'elif "status" in sys.argv: print(json.dumps({"loggedIn":True}))\n'
                'else: print(json.dumps({"is_error":True,"result":"synthetic failure"})); sys.exit(1)\n')
            if os.name == "nt":
                if not shutil.which("node.exe"):
                    self.skipTest("Node required for npm client fixtures")
                for name, package, source in (("codex", "@openai/codex", codex),
                                               ("claude", "@anthropic-ai/claude-code", claude)):
                    script = fake / "node_modules" / package / "fixture.py"
                    script.parent.mkdir(parents=True)
                    shutil.copyfile(source, script)
                    (script.parent / "package.json").write_text(
                        json.dumps({"name": package, "bin": {name: "fixture.js"}}), encoding="utf-8")
                    script.with_suffix(".js").write_text(
                        "const r = require('child_process').spawnSync(" + json.dumps(sys.executable) +
                        ", [__dirname + '/fixture.py', ...process.argv.slice(2)], {stdio:'inherit'}); process.exit(r.status);",
                        encoding="utf-8")
                    (fake / (name + ".cmd")).write_text("@exit /b 99", encoding="utf-8")
            else:
                codex.chmod(0o700)
                claude.chmod(0o700)
            auth = root / "auth"
            auth.mkdir()
            (auth / "auth.json").write_text("{}")
            env = {**os.environ, "PATH": str(fake) + os.pathsep + os.environ["PATH"], "CODEX_HOME": str(auth)}
            output = root / "runs"
            result = subprocess.run([sys.executable, str(scripts / "eval-suite.py"),
                                     "--hosts", "claude,codex", "--run", "--max-calls", "4",
                                     "--output-dir", str(output)], env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 1)
            report = json.loads(next(output.glob("*/report.json")).read_text())
            statuses = {pair["host"]: pair["status"] for pair in report["pairs"]}
            self.assertEqual(statuses, {"claude": "failed", "codex": "completed"})
            self.assertEqual(report["client_executions_attempted"], 4)
            # The same direct pair output can be used twice; inherited permissions
            # on the Codex-written answer are normalized after each successful arm.
            direct = root / "direct answers"
            pair_env = {**env, "EVAL_OUTPUT_DIR": str(direct)}
            command = [sys.executable, str(scripts / "eval-pair.py"), "codex", prompt]
            for _ in range(2):
                result = subprocess.run(command, env=pair_env, capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual((direct / "codex-before.md").read_text(encoding="utf-8"), "answer")
            before_metrics = json.loads((direct / "codex-before-metrics.json").read_text(encoding="utf-8"))
            after_metrics = json.loads((direct / "codex-after-metrics.json").read_text(encoding="utf-8"))
            self.assertNotIn("codex_guide_sha256", before_metrics)
            self.assertEqual(after_metrics["codex_guide_sha256"],
                             hashlib.sha256(b"detailed guide").hexdigest())
            # A subsequent run without an answer cannot inherit a previous success.
            fixture = (fake / "node_modules/@openai/codex/fixture.py") if os.name == "nt" else codex
            fixture.write_text(fixture.read_text(encoding="utf-8").replace(
                ' pathlib.Path(sys.argv[sys.argv.index("--output-last-message")+1]).write_text("answer")\n', ""),
                encoding="utf-8")
            result = subprocess.run(command, env=pair_env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertFalse((direct / "codex-before.md").exists())
            metrics = json.loads((direct / "codex-before-metrics.json").read_text(encoding="utf-8"))
            self.assertEqual(metrics["status"], "missing_answer")



if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
"""Validate real RTK mappings and CodeGraph MCP without model calls or indexes."""

import argparse
import importlib.util
import json
import os
from pathlib import Path
import queue
import threading
import subprocess
import tempfile
import time

from evaluation_process import executable, private_directory, private_output_file, process_tree, protect_temporary_directory


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("rtk_hook", ROOT / "hooks/rtk.py")
HOOK = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(HOOK)


def mcp_smoke(project, env):
    request = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2024-11-05", "capabilities": {},
        "clientInfo": {"name": "cheapskate-smoke", "version": "1"}}}
    responses = queue.Queue()
    initialized = False

    def read_messages(stream):
        try:
            for line in stream:
                responses.put(line)
        finally:
            responses.put(None)

    with process_tree(["codegraph", "serve", "--mcp", "--no-watch", "--path", str(project)],
                      cwd=project, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                      stderr=subprocess.DEVNULL, encoding="utf-8") as process:
        reader = threading.Thread(target=read_messages, args=(process.stdout,), daemon=True)
        reader.start()
        try:
            process.stdin.write(json.dumps(request) + "\n")
            process.stdin.flush()
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                try:
                    line = responses.get(timeout=max(0, deadline - time.monotonic()))
                except queue.Empty:
                    break
                if line is None:
                    break
                response = json.loads(line)
                if response.get("id") == 1:
                    initialized = isinstance(response.get("result", {}).get("capabilities"), dict)
                    break
        finally:
            process.stdin.close()
    reader.join(timeout=2)
    process.stdout.close()
    return {"initialized": initialized, "index_created": (project / ".codegraph").exists(),
            "scope": "protocol_handshake_not_code_navigation"}


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", action="store_true")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "evals/local/integration")
    args = parser.parse_args()
    if not args.run:
        print("Preview: synthetic temporary Git fixture, isolated RTK database, hook JSON, MCP handshake. No model calls.")
        return 0
    private_directory(args.output_dir, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="cheapskate-integration-") as temporary:
        protect_temporary_directory(temporary)
        project = Path(temporary).resolve()
        env = {**os.environ, "RTK_DB_PATH": str(project / "rtk-history.db"),
               "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}

        def git(*command):
            result = subprocess.run(["git", "-c", "core.hooksPath=" + os.devnull,
                "-c", "user.name=Cheapskate", "-c", "user.email=benchmark@example.invalid",
                "-c", "commit.gpgsign=false", *command], cwd=project, env=env,
                capture_output=True, encoding="utf-8", check=True)
            return result.stdout

        git("init", "-q")
        for index in range(5):
            (project / "fixture.txt").write_text(f"fixture {index}\n")
            git("add", "fixture.txt")
            git("commit", "-q", "-m", f"sentinel-{index}")
        native = git("log", "-5")
        rtk = executable(["rtk"], env)[0]
        optimized = subprocess.run([rtk, "git", "log", "-5"], cwd=project, env=env,
                                   capture_output=True, encoding="utf-8", check=True).stdout
        sentinels = all(f"sentinel-{index}" in text for index in range(5) for text in (native, optimized))
        event = {"tool_name": "Bash", "tool_input": {"command": "git status", "timeout": 10}}
        codex = HOOK.rewrite(event, rtk, "codex")
        claude = HOOK.rewrite(event, rtk, "claude")
        hooks = {"codex_hint": bool(codex and codex["hookSpecificOutput"].get("additionalContext")),
                 "claude_rewrite": bool(claude and claude["hookSpecificOutput"].get("updatedInput")),
                 "no_permission_decisions": all("permissionDecision" not in (item or {}).get("hookSpecificOutput", {})
                                              for item in (codex, claude)),
                 "scope": "standalone_hook_not_client_session"}
        report = {"schema": 1, "rtk": {"native_bytes": len(native.encode()),
            "optimized_bytes": len(optimized.encode()), "native_lines": len(native.splitlines()),
            "optimized_lines": len(optimized.splitlines()), "sentinels_preserved": sentinels,
            "output_bytes_reduction_percent": round(100 * (1 - len(optimized.encode()) / len(native.encode())), 2),
            "scope": "output_bytes_not_provider_tokens_or_billing"}, "hooks": hooks,
            "codegraph": mcp_smoke(project, env)}
        for name in ("integration.json", "native-log.txt", "rtk-log.txt"):
            private_output_file(args.output_dir / name)
        (args.output_dir / "integration.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        (args.output_dir / "native-log.txt").write_text(native, encoding="utf-8")
        (args.output_dir / "rtk-log.txt").write_text(optimized, encoding="utf-8")
        print(json.dumps(report, indent=2))
        return 0 if (sentinels and all(hooks[name] for name in ("codex_hint", "claude_rewrite", "no_permission_decisions"))
                     and report["codegraph"]["initialized"] and not report["codegraph"]["index_created"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())

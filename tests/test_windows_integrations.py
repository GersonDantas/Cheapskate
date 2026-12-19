"""Windows integration planning and exact artifact selection without provider calls."""
import base64
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "hooks"))
import cheapskate as installer
import rtk


class WindowsIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.home = Path(self.temporary.name).resolve() / "user café 🎯"
        self.environment = patch.dict(os.environ, {"CODEX_HOME": str(self.home / ".codex"),
                                                 "CLAUDE_CONFIG_DIR": str(self.home / ".claude")})
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.platform = patch.object(installer.platform, "system", return_value="Windows")
        self.platform.start()
        self.addCleanup(self.platform.stop)
        self.instance = installer.Installer(self.home)

    def test_pinned_windows_graphify_skill(self):
        resources = {(name, path): spec for name, path, spec in installer.skill_resources(self.instance.manifest)}
        self.assertTrue(resources[("graphify", "SKILL.md")]["url"].endswith("skill-windows.md"))
        self.assertIn("/skills/windows/references/", resources[("graphify", "references/query.md")]["url"])

    def test_rtk_zip_validates_and_uses_exact_windows_binary(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("rtk.exe", b"opaque fixture")
        manifest = self.instance.manifest["rtk"]
        self.assertTrue(manifest["artifacts"]["windows-x86_64"]["url"].endswith("windows-msvc.zip"))
        self.instance.prepare_state()
        with patch.object(installer, "download", return_value=buffer.getvalue()) as download, patch.object(installer, "version", return_value=manifest["version"]):
            tools = self.instance.install_dependencies({"rtk": None})
        download.assert_called_once_with(manifest["artifacts"]["windows-x86_64"])
        self.assertEqual(Path(tools["rtk"]).name, "rtk.exe")
        self.assertEqual(Path(tools["rtk"]).read_bytes(), b"opaque fixture")

    def test_windows_hooks_are_reusable_and_mcp_executes_node_directly(self):
        native = self.instance.runtime_tool("codegraph")
        root = native.parent.parent
        native.parent.mkdir(parents=True)
        native.touch()
        (root / "node.exe").touch()
        script = root / "lib/dist/bin/codegraph.js"
        script.parent.mkdir(parents=True)
        script.touch()
        self.assertEqual(installer.codegraph_windows_command(native), native)
        self.assertEqual(installer.tool_command(native)[-1], str(script))
        tools = {"rtk": str(self.instance.runtime_tool("rtk")), "codegraph": str(native),
                 "graphify": str(self.instance.runtime_tool("graphify"))}
        skills = {name if relative == "SKILL.md" else f"{name}/{relative}": b"fixture"
                  for name, relative, spec in installer.skill_resources(self.instance.manifest)}
        desired = self.instance.desired(True, tools, skills)
        for host, path in (("claude", self.instance.claude / "settings.json"), ("codex", self.instance.codex / "hooks.json")):
            handlers = json.loads(base64.b64decode(desired[str(path)]["data"]))["hooks"]["PreToolUse"]
            command = handlers[0]["hooks"][0]["command"]
            self.assertTrue(installer.own_windows_hook(command, self.instance.active / "hooks/rtk.py", host))
            self.assertEqual(handlers[0]["matcher"], "^(Bash|PowerShell)$" if host == "claude" else "^Bash$")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(base64.b64decode(desired[str(path)]["data"]))
        repeated = self.instance.desired(True, tools, skills)
        for path in (self.instance.claude / "settings.json", self.instance.codex / "hooks.json"):
            self.assertEqual(desired[str(path)], repeated[str(path)])
        config = base64.b64decode(desired[str(self.instance.codex / "config.toml")]["data"]).decode()
        server = installer.tomllib.loads(config)["mcp_servers"]["codegraph"]
        self.assertEqual(server["command"], str(root / "node.exe"))
        self.assertEqual(server["args"][-2:], ["serve", "--mcp"])

    def test_missing_windows_codegraph_runtime_can_be_provisioned_again(self):
        self.instance.registry["tools"] = {"codegraph": str(self.instance.runtime_tool("codegraph"))}
        with patch.object(installer.shutil, "which", return_value=None):
            self.assertIsNone(self.instance.tools()["codegraph"])

    def test_windows_override_hook_is_not_silently_duplicated(self):
        path = self.instance.codex / "hooks.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"hooks": {"PreToolUse": [{"matcher": "^Bash$", "hooks": [
            {"type": "command", "command": "echo noop", "commandWindows": "rtk.exe hook codex"}
        ]}]}}), encoding="utf-8")
        tools = {name: str(self.instance.runtime_tool(name)) for name in ("rtk", "codegraph", "graphify")}
        with self.assertRaises(installer.Conflict):
            self.instance.desired(True, tools)

    @unittest.skipUnless(os.name == "nt", "Real Windows transaction")
    def test_windows_full_profile_preserves_and_restores_configuration(self):
        instance = self.instance
        config = instance.codex / "config.toml"
        config.parent.mkdir(parents=True)
        original = b'model = "existing-model"\n'
        config.write_bytes(original)
        tools = {name: sys.executable for name in ("rtk", "codegraph", "graphify")}
        skills = {name if relative == "SKILL.md" else f"{name}/{relative}": b"fixture"
                  for name, relative, spec in installer.skill_resources(instance.manifest)}
        instance.apply(instance.desired(True, tools, skills), True, tools)
        instance.verify_owned()
        self.assertEqual(instance.apply(instance.desired(True, tools, skills), True, tools), 0)
        instance.uninstall()
        self.assertEqual(config.read_bytes(), original)
        instance.recover(installer.read_json(instance.transaction_path, {}))
        instance.verify_owned()
        self.assertEqual(instance.registry["profile"], "full")
        instance.uninstall()
        self.assertEqual(config.read_bytes(), original)

    def test_powershell_only_rewrites_supported_external_commands(self):
        event = {"tool_name": "PowerShell", "tool_input": {"command": "git status", "timeout": 1}}
        result = subprocess.CompletedProcess([], 0, "rtk git status\n", "")
        with patch.object(rtk.subprocess, "run", return_value=result):
            output = rtk.rewrite(event, "rtk.exe")
            self.assertEqual(output["hookSpecificOutput"]["updatedInput"]["command"], "rtk git status")
            self.assertNotIn("permissionDecision", output["hookSpecificOutput"])
            for command in ("ls", "Get-ChildItem", "git status | Write-Host", "git status $(foo)"):
                event["tool_input"]["command"] = command
                self.assertIsNone(rtk.rewrite(event, "rtk.exe"))


if __name__ == "__main__":
    unittest.main()

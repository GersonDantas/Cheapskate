# Windows installation and recovery

Native Windows 11 x64 uses the same installer and recovery process as macOS.
Use a regular user account and a local NTFS user directory. Preview the guided
setup in PowerShell before installing prerequisites or modifying your PATH.

```powershell
.\scripts\bootstrap.ps1 -DryRun
.\scripts\bootstrap.ps1
```

The setup reuses existing Python 3.11+, Node.js/npm, pipx, Codex and Claude Code.
If components are missing, it displays the plan and asks before installation.
WinGet supplies Python and Claude Code, Node uses its official x64 LTS ZIP and
checksum, pipx uses Python, and Codex uses its official npm package. The user
PATH is updated, and each client login is voluntary. Package installation,
PATH changes and client logins remain after rollback or uninstall.

For instructions alone, invoke the Python installer directly. If Python is
not registered with `py`, use your Python 3.11+ executable directly.

```powershell
py -3.11 scripts/cheapskate.py install --instructions-only --dry-run
py -3.11 scripts/cheapskate.py install --instructions-only
py -3.11 scripts/cheapskate.py check
py -3.11 scripts/cheapskate.py audit
py -3.11 scripts/cheapskate.py update --dry-run
```

The installer manages files under the user profile and respects `CODEX_HOME`
and `CLAUDE_CONFIG_DIR`. Use the clone for updates. The installed
`%USERPROFILE%\.local\bin\cheapskate.cmd` can be used for diagnostics and
recovery; add that directory to your user PATH to invoke it by name.

The journal preserves the original file bytes and Windows file protection.
Directories or files reached through junctions, symbolic links or other reparse
points are rejected. The state directory and journal are private; unexpected
permissions or changes cause the installer to refuse the operation. The
installer also refuses EFS-encrypted files and directories. Keep the backup
private.

```powershell
py -3.11 scripts/cheapskate.py rollback --dry-run
py -3.11 scripts/cheapskate.py rollback
py -3.11 scripts/cheapskate.py uninstall --dry-run
py -3.11 scripts/cheapskate.py uninstall
```

For the full profile, use `install` without `--instructions-only`. The installer
verifies the pinned RTK x64 ZIP, installs CodeGraph's Windows package through
npm and Graphify through pipx, and copies the pinned Windows Graphify skill.
`--with-team` also registers the optional Personal Agent Team plugin.

The RTK hook supplies Codex with command hints and rewrites supported Claude
Code commands with normal permission processing. On Windows it restricts
automatic mappings to known external commands such as Git, npm and ripgrep.
PowerShell aliases, expressions and arbitrary cmdlets continue through their
normal shell. Trust the Codex hook in `/hooks` and start new client sessions.

Run the opt-in tool smoke test with `py -3.11 tests/smoke_installer.py --run`.
It uses a temporary home and verifies the pinned tools without model calls.
Actual authenticated client and hook behavior on a Windows 11 user machine
still needs independent validation before a release can claim full parity.

## Evaluations

The same synthetic-suite and real-prompt approval controls apply on Windows.
Use Python directly from PowerShell:

```powershell
py -3.11 scripts/eval-suite.py
py -3.11 scripts/collect-real-prompts.py
py -3.11 scripts/integration-smoke.py
```

The preview commands do not run models. A selected evaluation run requires the
same explicit `--run`, client execution cap and, for real prompts, reviewed
SHA-256 as on macOS. Windows uses private ACLs for evaluation output and
temporary credential copies, and a Job Object terminates timed-out client
process trees. The integration smoke supports the native managed launchers.
Use `--run` on the integration smoke only to execute the local Git, RTK and
CodeGraph checks. Real-prompt previews remain local until reviewed and approved.

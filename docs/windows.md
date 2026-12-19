# Windows installation and recovery

The instructions profile supports native Windows 11 x64 with Python 3.11+.
Use a regular user account and a local NTFS user directory. If Python is not
registered with `py`, invoke your Python 3.11+ executable directly.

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

The installer currently enables the instructions profile on Windows. Full
integrations and the optional team plugin remain available on macOS.

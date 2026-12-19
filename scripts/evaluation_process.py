"""Process-tree lifetime and native executable lookup for evaluation commands."""

import importlib.util
import json
import os
from pathlib import Path
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager


def private_directory(path, *, exist_ok=False):
    """Create private output space, rejecting existing untrusted Windows paths."""
    path = Path(path).absolute()
    if os.name != "nt":
        path.mkdir(parents=True, exist_ok=exist_ok)
        return
    from windows_security import is_private_windows_path, private_windows_acl, set_windows_acl

    for part in (path, *path.parents):
        if part.exists() or part.is_symlink():
            if part.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                raise OSError(f"Refusing reparse-point evaluation directory: {part}")
    acl = private_windows_acl(directory=True)
    if path.exists():
        if not exist_ok or not path.is_dir() or not is_private_windows_path(path, directory=True):
            raise OSError(f"Evaluation directory must have private Windows permissions: {path}")
    else:
        path.mkdir(parents=True)
        set_windows_acl(path, acl)


def protect_temporary_directory(path):
    if os.name == "nt":
        from windows_security import private_windows_acl, set_windows_acl
        set_windows_acl(path, private_windows_acl(directory=True))


def private_output_file(path):
    """Refuse to write through an old link or a permissive Windows file."""
    if os.name != "nt":
        return
    from windows_security import is_private_windows_path, private_windows_acl, set_windows_acl

    path = Path(path)
    acl = private_windows_acl()
    if path.exists() or path.is_symlink():
        if (path.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
                or not path.is_file() or not is_private_windows_path(path)):
            raise OSError(f"Evaluation file must have private Windows permissions: {path}")
    else:
        path.touch(exist_ok=False)
        set_windows_acl(path, acl)


def normalize_answer_file(path):
    """Pin an answer created by a client inside an already verified private directory."""
    if os.name != "nt":
        return
    from windows_security import private_windows_acl, set_windows_acl

    if path.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT or not path.is_file():
        raise OSError(f"Refusing non-regular evaluation answer: {path}")
    set_windows_acl(path, private_windows_acl())


def managed_windows_command(path):
    home = Path.home()
    name = path.stem.lower()
    if name not in ("rtk", "codegraph", "graphify") or path != home / ".local/bin" / f"{name}.cmd":
        return None
    source = Path(__file__).resolve().parent / "cheapskate.py"
    spec = importlib.util.spec_from_file_location("evaluation_installer", source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    try:
        installer = module.Installer(home)
        # Check the launcher and its recorded snapshot, including its permissions,
        # before using the registered native runtime instead of executing the shim.
        launcher = installer.home / ".local/bin" / f"{name}.cmd"
        if str(launcher) not in installer.registry["files"] or installer.pending():
            raise OSError(f"Unverified Cheapskate launcher: {path}")
        installer.verify_owned()
        target = Path(installer.registry["tools"][name])
        if not target.is_absolute() or not target.is_file():
            raise OSError(f"Invalid Cheapskate runtime: {target}")
        if name == "codegraph":
            target = module.codegraph_windows_command(target)
        command = module.tool_command(target)
        if Path(command[0]).suffix.lower() != ".exe" or not Path(command[0]).is_file():
            raise OSError(f"Unsupported Cheapskate runtime: {target}")
        for item in (target, Path(command[0])):
            module.parent_guard(item)
            module.windows_path_guard(item)
        generated = module.windows_launcher(" ".join('"' + str(arg).replace("%", "%%") + '"' for arg in command))
        if launcher.read_bytes() != generated:
            raise OSError(f"Cheapskate launcher does not match its registered runtime: {launcher}")
        return command
    except (module.Conflict, KeyError, TypeError, ValueError) as exc:
        raise OSError(f"Cannot verify Cheapskate launcher: {path}") from exc


def executable(command, env=None):
    """Resolve npm's Windows shims without invoking a command shell on prompt text."""
    if os.name != "nt":
        return command
    target = shutil.which(command[0], path=None if env is None else env.get("PATH"))
    if not target:
        raise FileNotFoundError(command[0])
    path = Path(target)
    if path.suffix.lower() not in (".cmd", ".bat"):
        return [target, *command[1:]]
    managed = managed_windows_command(path)
    if managed:
        return [*managed, *command[1:]]
    packages = {"codex": "@openai/codex", "claude": "@anthropic-ai/claude-code",
                "codegraph": "@colbymchenry/codegraph"}
    package = packages.get(path.stem.lower())
    if package:
        for modules in (path.parent / "node_modules", path.parent.parent):
            root = modules / package
            manifest = root / "package.json"
            if manifest.is_file():
                data = json.loads(manifest.read_text(encoding="utf-8"))
                if data.get("name") != package:
                    continue
                entry = data.get("bin", {})
                entry = entry.get(path.stem.lower()) if isinstance(entry, dict) else entry
                if isinstance(entry, str):
                    script = (root / entry).resolve()
                    if script.is_relative_to(root.resolve()) and script.is_file():
                        node = shutil.which("node.exe", path=None if env is None else env.get("PATH"))
                        if node:
                            return [node, str(script), *command[1:]]
    raise OSError(f"Unsupported command shim: {path.name}; use a native executable or npm installation")


if os.name == "nt":
    import ctypes
    from ctypes import wintypes

    class BasicLimit(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class IoCounters(ctypes.Structure):
        _fields_ = [(name, ctypes.c_uint64) for name in (
            "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
            "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

    class ExtendedLimit(ctypes.Structure):
        _fields_ = [("BasicLimitInformation", BasicLimit), ("IoInfo", IoCounters),
                    *[(name, ctypes.c_size_t) for name in (
                        "ProcessMemoryLimit", "JobMemoryLimit", "PeakProcessMemoryUsed",
                        "PeakJobMemoryUsed")]]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR)
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int,
                                              ctypes.c_void_p, wintypes.DWORD)
    kernel.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    kernel.TerminateJobObject.argtypes = (wintypes.HANDLE, wintypes.UINT)
    kernel.TerminateJobObject.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)

    def create_job():
        job = kernel.CreateJobObjectW(None, None)
        if not job:
            raise ctypes.WinError(ctypes.get_last_error())
        limits = ExtendedLimit()
        limits.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not kernel.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
            error = ctypes.WinError(ctypes.get_last_error())
            kernel.CloseHandle(job)
            raise error
        return job


@contextmanager
def process_tree(command, **kwargs):
    """Keep every descendant inside a job on Windows and a group on POSIX."""
    command = executable(command, kwargs.get("env"))
    if os.name == "nt":
        with tempfile.TemporaryDirectory(prefix="cheapskate-process-") as temporary:
            protect_temporary_directory(temporary)
            gate = Path(temporary) / "ready"
            job = create_job()
            process = None
            assigned = False
            try:
                process = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), str(gate), *command], **kwargs)
                if not kernel.AssignProcessToJobObject(job, int(process._handle)):
                    raise ctypes.WinError(ctypes.get_last_error())
                assigned = True
                gate.touch()
                yield process
            finally:
                if assigned and process is not None and process.poll() is None:
                    kernel.TerminateJobObject(job, 1)
                kernel.CloseHandle(job)
                if process is not None:
                    if not assigned and process.poll() is None:
                        process.kill()
                    process.wait()
        return
    process = subprocess.Popen(command, start_new_session=True, **kwargs)
    try:
        yield process
    finally:
        try:
            os.killpg(process.pid, signal.SIGTERM)
            process.wait(timeout=2)
        except (ProcessLookupError, subprocess.TimeoutExpired):
            pass
        finally:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()


if __name__ == "__main__":
    # The wrapper cannot start a client until its parent has assigned the job.
    # If the parent exits before assignment, no command runs.
    gate = Path(sys.argv[1])
    deadline = time.monotonic() + 15
    while not gate.exists():
        if time.monotonic() >= deadline:
            raise SystemExit(1)
        time.sleep(0.01)
    raise SystemExit(subprocess.call(sys.argv[2:]))

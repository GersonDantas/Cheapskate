"""Native Windows DACL operations. No third-party dependencies."""
import csv
import functools
import os
import re
import subprocess

WINDOWS = os.name == "nt"
if WINDOWS:
    import ctypes
    from ctypes import wintypes


if WINDOWS:
    security = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    convert_to_string = security.ConvertSecurityDescriptorToStringSecurityDescriptorW
    convert_to_string.argtypes = [wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD,
                                 ctypes.POINTER(wintypes.LPWSTR), ctypes.POINTER(wintypes.DWORD)]
    convert_from_string = security.ConvertStringSecurityDescriptorToSecurityDescriptorW
    convert_from_string.argtypes = [wintypes.LPCWSTR, wintypes.DWORD,
                                   ctypes.POINTER(wintypes.LPVOID), ctypes.POINTER(wintypes.DWORD)]
    get_security = security.GetFileSecurityW
    get_security.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.LPVOID,
                             wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    set_security = security.SetFileSecurityW
    set_security.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.LPVOID]
    kernel.LocalFree.argtypes = [wintypes.LPVOID]
    kernel.LocalFree.restype = wintypes.LPVOID


def windows_security_descriptor(path, info):
    size = wintypes.DWORD()
    get_security(str(path), info, None, 0, ctypes.byref(size))
    if not size.value:
        raise ctypes.WinError(ctypes.get_last_error())
    descriptor = ctypes.create_string_buffer(size.value)
    if not get_security(str(path), info, descriptor, size, ctypes.byref(size)):
        raise ctypes.WinError(ctypes.get_last_error())
    result = wintypes.LPWSTR()
    if not convert_to_string(descriptor, 1, info, ctypes.byref(result), None):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return result.value
    finally:
        kernel.LocalFree(ctypes.cast(result, wintypes.LPVOID))


def windows_acl(path):
    return windows_security_descriptor(path, 4)


def windows_owner(path):
    return windows_security_descriptor(path, 1)


def set_windows_acl(path, acl):
    if windows_acl(path) == acl:
        return
    descriptor = wintypes.LPVOID()
    if not convert_from_string(acl, 1, ctypes.byref(descriptor), None):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        # Keep the ACL protection flag, including existing inherited ACLs.
        protection = 0x80000000 if acl.startswith("D:P") else 0x20000000
        if not set_security(str(path), 4 | protection, descriptor):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        kernel.LocalFree(descriptor)
    if windows_acl(path) != acl:
        raise OSError(f"Permissões Windows não puderam ser preservadas: {path}")


@functools.lru_cache(maxsize=1)
def windows_user_sid():
    whoami = os.path.join(os.environ["SystemRoot"], "System32", "whoami.exe")
    result = subprocess.run([whoami, "/user", "/fo", "csv", "/nh"],
                            capture_output=True, check=True)
    # SID is ASCII; the account name may use an unrelated OEM code page.
    sid = next(csv.reader(result.stdout.decode("ascii", errors="replace").splitlines()))[1]
    if not re.fullmatch(r"S-1-(?:\d+-)*\d+", sid):
        raise OSError("Não foi possível identificar o usuário Windows")
    return sid


def private_windows_acl(directory=False):
    inherit = "OICI" if directory else ""
    return f"D:P(A;{inherit};FA;;;{windows_user_sid()})(A;{inherit};FA;;;SY)"


def trusted_windows_owner(path):
    # An elevated token may create objects owned by BUILTIN Administrators.
    # Administrators and SYSTEM can already take ownership of local files.
    return windows_owner(path) in {f"O:{windows_user_sid()}", "O:BA", "O:SY"}


def is_private_windows_path(path, directory=False):
    return trusted_windows_owner(path) and windows_acl(path) == private_windows_acl(directory)

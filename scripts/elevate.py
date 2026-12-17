"""
Administrator rights on demand.

Pinaltune no longer runs as Administrator all the time. The few things that really need it
(the 'ls' shortcut of Pinalto's Config, and Update Windows) start a SECOND copy of Pinaltune,
elevated, just for that task:

    Pinaltune.exe --admin-task <name>      (Windows shows the UAC prompt once)

run_elevated() waits for that window to close, so the menu continues where it was.
"""

import ctypes
import sys
from ctypes import wintypes

import integration

SEE_MASK_NOCLOSEPROCESS = 0x00000040
SW_SHOWNORMAL = 1
INFINITE = 0xFFFFFFFF


class _SHELLEXECUTEINFOW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD), ("fMask", ctypes.c_ulong), ("hwnd", wintypes.HWND),
        ("lpVerb", wintypes.LPCWSTR), ("lpFile", wintypes.LPCWSTR), ("lpParameters", wintypes.LPCWSTR),
        ("lpDirectory", wintypes.LPCWSTR), ("nShow", ctypes.c_int), ("hInstApp", wintypes.HINSTANCE),
        ("lpIDList", ctypes.c_void_p), ("lpClass", wintypes.LPCWSTR), ("hkeyClass", wintypes.HKEY),
        ("dwHotKey", wintypes.DWORD), ("hIconOrMonitor", wintypes.HANDLE), ("hProcess", wintypes.HANDLE),
    ]


def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def run_elevated(task):
    """Runs `Pinaltune --admin-task <task>` as Administrator and waits until it finishes.
    Returns True when it ran, False when UAC was declined or it could not start."""
    program, args = integration.ui_command()
    parameters = f"{args} --admin-task {task}".strip()
    info = _SHELLEXECUTEINFOW()
    info.cbSize = ctypes.sizeof(info)
    info.fMask = SEE_MASK_NOCLOSEPROCESS
    info.lpVerb = "runas"
    info.lpFile = program
    info.lpParameters = parameters
    info.lpDirectory = integration.app_dir()
    info.nShow = SW_SHOWNORMAL
    try:
        if not ctypes.windll.shell32.ShellExecuteExW(ctypes.byref(info)):
            return False  # UAC declined (error 1223) or failed
        if info.hProcess:
            ctypes.windll.kernel32.WaitForSingleObject(info.hProcess, INFINITE)
            ctypes.windll.kernel32.CloseHandle(info.hProcess)
        return True
    except Exception:
        return False

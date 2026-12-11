"""
Fast console helpers.

os.system("cls") starts a brand-new cmd.exe every time (slow, and antivirus scans each
process start) - and the menu redraws on EVERY key press. Here the screen is cleared
with an ANSI escape instead, which is instant.
"""

import ctypes
import os
import sys

_ENABLE_VIRTUAL_TERMINAL_PROCESSING = 0x0004
_STD_OUTPUT_HANDLE = -11


def enable_vt():
    """Turns on ANSI escape handling for this console. Returns True when it is on."""
    try:
        k32 = ctypes.windll.kernel32
        k32.GetStdHandle.restype = ctypes.c_void_p
        k32.GetConsoleMode.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
        k32.SetConsoleMode.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        handle = k32.GetStdHandle(_STD_OUTPUT_HANDLE)
        mode = ctypes.c_ulong()
        if not k32.GetConsoleMode(handle, ctypes.byref(mode)):
            return False
        if mode.value & _ENABLE_VIRTUAL_TERMINAL_PROCESSING:
            return True
        return bool(k32.SetConsoleMode(handle, mode.value | _ENABLE_VIRTUAL_TERMINAL_PROCESSING))
    except Exception:
        return False


def clear():
    """Clears the screen without spawning a process (falls back to cls/clear)."""
    if os.name == "nt" and enable_vt():
        sys.stdout.write("\033[2J\033[3J\033[H")
        sys.stdout.flush()
        return
    os.system("cls" if os.name == "nt" else "clear")


def set_title(text):
    """Sets the console window title without spawning cmd.exe."""
    try:
        ctypes.windll.kernel32.SetConsoleTitleW(text)
    except Exception:
        os.system(f"title {text}")

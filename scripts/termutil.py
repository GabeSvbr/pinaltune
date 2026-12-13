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


def set_window_icon(path):
    """Gives the console window (title bar + taskbar button) the icon in `path`.
    Without this, a console window that has its own AppUserModelID can end up with the
    generic Windows icon. Returns True when the icon was applied.
    (Under Windows Terminal the visible window belongs to the Terminal, which keeps its own icon.)"""
    try:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        if not os.path.isfile(path):
            return False

        kernel32.GetConsoleWindow.restype = ctypes.c_void_p
        hwnd = kernel32.GetConsoleWindow()
        if not hwnd:
            return False

        user32.LoadImageW.restype = ctypes.c_void_p
        user32.LoadImageW.argtypes = [
            ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint,
            ctypes.c_int, ctypes.c_int, ctypes.c_uint,
        ]
        user32.SendMessageW.restype = ctypes.c_void_p
        user32.SendMessageW.argtypes = [
            ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p,
        ]

        IMAGE_ICON, LR_LOADFROMFILE = 1, 0x0010
        WM_SETICON, ICON_SMALL, ICON_BIG = 0x0080, 0, 1
        SM_CXICON, SM_CYICON, SM_CXSMICON, SM_CYSMICON = 11, 12, 49, 50

        applied = False
        for which, cx, cy in (
            (ICON_SMALL, SM_CXSMICON, SM_CYSMICON),
            (ICON_BIG, SM_CXICON, SM_CYICON),
        ):
            # the .ico has several sizes; Windows picks the one that fits best
            handle = user32.LoadImageW(
                None, path, IMAGE_ICON,
                user32.GetSystemMetrics(cx), user32.GetSystemMetrics(cy), LR_LOADFROMFILE,
            )
            if handle:
                user32.SendMessageW(hwnd, WM_SETICON, which, handle)  # kept for the life of the process
                applied = True
        return applied
    except Exception:
        return False

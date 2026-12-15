"""
Copies text to the Windows clipboard (Unicode, so accents and symbols survive).

Uses the Win32 clipboard API directly - no subprocess, no PowerShell. The old approach
(clip.exe) reads the text as ANSI and mangles anything that is not plain ASCII, which is
a problem for hardware names like "NVIDIA GeForce RTX 4070 ™".
"""

import ctypes
import os
import subprocess
import time

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002


def _copy_win32(text):
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    user32.OpenClipboard.argtypes = [ctypes.c_void_p]
    user32.OpenClipboard.restype = ctypes.c_int
    user32.EmptyClipboard.restype = ctypes.c_int
    user32.CloseClipboard.restype = ctypes.c_int
    user32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
    user32.SetClipboardData.restype = ctypes.c_void_p
    kernel32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalFree.argtypes = [ctypes.c_void_p]

    # Windows apps expect CRLF line breaks; the text must end with a NUL character
    data = (text.replace("\r\n", "\n").replace("\n", "\r\n") + "\0").encode("utf-16-le")

    for _ in range(20):  # another program may be holding the clipboard for a moment
        if user32.OpenClipboard(None):
            break
        time.sleep(0.05)
    else:
        return False

    try:
        user32.EmptyClipboard()
        handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
        if not handle:
            return False
        pointer = kernel32.GlobalLock(handle)
        if not pointer:
            kernel32.GlobalFree(handle)
            return False
        ctypes.memmove(pointer, data, len(data))
        kernel32.GlobalUnlock(handle)
        if not user32.SetClipboardData(CF_UNICODETEXT, handle):
            kernel32.GlobalFree(handle)
            return False
        return True  # the clipboard owns the memory now
    finally:
        user32.CloseClipboard()


def _copy_powershell(text):
    """Fallback: Set-Clipboard. The text travels in an environment variable (Unicode-safe)."""
    system_root = os.environ.get("SystemRoot", r"C:\Windows")
    exe = os.path.join(system_root, "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    env = os.environ.copy()
    env["PINALTUNE_CLIP"] = text
    subprocess.run(
        [exe if os.path.isfile(exe) else "powershell", "-NoProfile", "-NonInteractive",
         "-Command", "Set-Clipboard -Value $env:PINALTUNE_CLIP"],
        env=env, check=True, capture_output=True, timeout=30,
        creationflags=0x08000000 if os.name == "nt" else 0,
    )


def copy_text(text):
    """Copies `text` to the clipboard (paste with Ctrl+V). Returns True on success."""
    try:
        if _copy_win32(text):
            return True
    except Exception:
        pass
    try:
        _copy_powershell(text)
        return True
    except Exception:
        return False

"""
Pinaltune tray helper.

Runs in the background (no console window) and puts an icon in the Windows
notification area (the "^" hidden-icons menu, next to the clock).

  - Click on the icon / "Open Pinaltune"  -> opens the manager (asks for admin as usual)
  - "Boot on startup"                     -> toggles automatic start on login
  - "Download Youtube Video"              -> opens a prompt: paste the link, choose MP4/MP3, download
  - "Exit tray"                           -> closes this helper

Also runs the STW Notifications check (daily Save the World V-Bucks missions) while that
option is ON in the Setup Menu.

It runs WITHOUT admin rights on purpose: Windows does not start elevated programs
at login, and the manager itself asks for UAC when you open it.
"""

import ctypes
import os
import subprocess
import sys
import threading

_BASE_DIR = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_BASE_DIR, "scripts"))

import integration
import stw_notifier

import pystray
from PIL import Image

version = "2.7 TESTE PYGAME"
WINDOW_TITLE_PART = "PinalTune v"

_user32 = ctypes.windll.user32
_kernel32 = ctypes.windll.kernel32


def already_running():
    """Only one tray icon at a time (named mutex)."""
    _kernel32.CreateMutexW(None, False, "Pinaltune.Tray.SingleInstance")
    return _kernel32.GetLastError() == 183  # ERROR_ALREADY_EXISTS


def focus_open_manager():
    """If the manager window is already open, bring it to the front.
    Returns True when a window was found."""
    found = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def enum_proc(hwnd, _lparam):
        if not _user32.IsWindowVisible(hwnd):
            return True
        length = _user32.GetWindowTextLengthW(hwnd)
        if length == 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        _user32.GetWindowTextW(hwnd, buf, length + 1)
        if WINDOW_TITLE_PART in buf.value:
            found.append(hwnd)
            return False
        return True

    try:
        _user32.EnumWindows(enum_proc, 0)
    except Exception:
        return False

    if not found:
        return False

    hwnd = found[0]
    try:
        if _user32.IsIconic(hwnd):
            _user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        _user32.SetForegroundWindow(hwnd)
    except Exception:
        pass
    return True


def open_manager(icon=None, item=None):
    if focus_open_manager():
        return
    program, args = integration.ui_command()
    # "open" (not "runas"): the manager elevates itself, so UAC shows up once.
    _user32_shell = ctypes.windll.shell32
    _user32_shell.ShellExecuteW(
        None, "open", program, args or None, integration.app_dir(), 1
    )


def download_youtube(icon=None, item=None):
    """Opens the download prompt in its own console window. The app is started with --youtube,
    which asks for the link, offers MP4/MP3 and downloads. Downloading does not need admin, so
    the .exe is started as the current user (RunAsInvoker) and no UAC prompt shows up."""
    environment = os.environ.copy()
    environment["__COMPAT_LAYER"] = "RunAsInvoker"
    try:
        subprocess.Popen(
            integration.youtube_command_line(),
            env=environment,
            cwd=integration.app_dir(),
            creationflags=0x00000010,  # CREATE_NEW_CONSOLE
        )
    except OSError:
        # Could not start it that way: let Windows start it (may show the UAC prompt)
        program, args = integration.ui_command()
        ctypes.windll.shell32.ShellExecuteW(
            None, "open", program, f"{args} --youtube".strip(), integration.app_dir(), 1
        )


def toggle_startup(icon, item):
    integration.toggle_autostart()
    icon.update_menu()


def exit_tray(icon, item):
    icon.stop()


def load_icon():
    """Tray icon: icons/Eva_Icon_Tray.ico (the 64x64 frame of the .ico when it has one)."""
    path = os.path.join(_BASE_DIR, "icons", "Eva_Icon_Tray.ico")
    try:
        img = Image.open(path)
        sizes = img.info.get("sizes") or {img.size}
        if (64, 64) in sizes:
            img.size = (64, 64)
            img.load()
            return img.convert("RGBA")
        return img.convert("RGBA").resize((64, 64))
    except Exception:
        # Fallback: plain purple square so the tray never fails to start
        return Image.new("RGBA", (64, 64), (124, 77, 255, 255))


def main():
    if already_running():
        return

    try:  # drops the registry keys / icon the old Windows-toast notification created
        stw_notifier.cleanup_legacy_toast()
    except Exception:
        pass

    menu = pystray.Menu(
        pystray.MenuItem("Open Pinaltune", open_manager, default=True),
        pystray.MenuItem(
            "Boot on startup",
            toggle_startup,
            checked=lambda item: integration.is_autostart_enabled(),
        ),
        pystray.MenuItem("Download Youtube Video", download_youtube),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Exit tray", exit_tray),
    )

    icon = pystray.Icon("Pinaltune", load_icon(), f"Pinaltune v{version}", menu)
    stop_stw = threading.Event()

    def setup(icon):
        icon.visible = True
        # STW Notifications: looks at the daily reset (only acts while the option is ON)
        threading.Thread(
            target=stw_notifier.daily_loop, args=(stw_notifier.notify, stop_stw), daemon=True
        ).start()

    try:
        icon.run(setup=setup)
    finally:
        stop_stw.set()


if __name__ == "__main__":
    main()

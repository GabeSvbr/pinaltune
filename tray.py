"""
Pinaltune tray helper.

Runs in the background (no console window) and puts an icon in the Windows
notification area (the "^" hidden-icons menu, next to the clock).

  - Left click on the icon   -> opens Pinaltune directly (no interface)
  - Right click on the icon  -> custom menu (scripts/tray_ui.py): Open Pinaltune /
                                Download Web Media / STW Daily Missions /
                                Boot on Startup / Exit Tray
  - The icon has a green status dot.
  (If tkinter cannot start, pystray's native menu is used instead.)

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
import time

_BASE_DIR = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_BASE_DIR, "scripts"))

import integration
import stw_notifier
try:
    import tray_ui  # custom right-click menu (tkinter); without it the native pystray menu is used
except Exception:
    tray_ui = None

import pystray
from PIL import Image

version = "2.8.3"
WINDOW_TITLE_PART = "PinalTune v"

_user32 = ctypes.windll.user32
_kernel32 = ctypes.windll.kernel32


LOG_FILE = os.path.join(integration.CONFIG_DIR, "tray.log")


def log(message):
    """Appends a line to %APPDATA%\\Pinaltune\\tray.log. The tray has no console, so when it
    fails to start at login (Boot on startup) this file is the only way to see why."""
    try:
        os.makedirs(integration.CONFIG_DIR, exist_ok=True)
        if os.path.isfile(LOG_FILE) and os.path.getsize(LOG_FILE) > 100_000:
            os.remove(LOG_FILE)  # keeps the file small
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {message}\n")
    except Exception:
        pass


def log_exception(where):
    import traceback
    log(f"ERROR in {where}:\n{traceback.format_exc()}")


# ------------------------------------------------------------------ memory diagnostics (opt-in)
# To find out WHAT grows: create an empty file named  memdebug  in %APPDATA%\\Pinaltune  and restart the
# tray. Every 5 minutes it writes to  memdebug.log  (same folder): private memory, GDI / USER objects,
# handles, threads, Python objects, and the Python lines that allocated the most since the start.
# Private memory growing while the Python total stays flat = a native leak (Tk, pygame, Windows handles).

MEMDEBUG_FLAG = os.path.join(integration.CONFIG_DIR, "memdebug")
MEMDEBUG_LOG = os.path.join(integration.CONFIG_DIR, "memdebug.log")


class _PMC(ctypes.Structure):
    _fields_ = [("cb", ctypes.c_ulong), ("PageFaultCount", ctypes.c_ulong),
                ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t),
                ("PrivateUsage", ctypes.c_size_t)]


def _process_counters():
    """(working set MB, private MB, GDI objects, USER objects, handles) of this process."""
    _kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    proc = ctypes.c_void_p(_kernel32.GetCurrentProcess())
    pmc = _PMC()
    pmc.cb = ctypes.sizeof(pmc)
    ctypes.windll.psapi.GetProcessMemoryInfo(proc, ctypes.byref(pmc), pmc.cb)
    handles = ctypes.c_ulong()
    _kernel32.GetProcessHandleCount(proc, ctypes.byref(handles))
    return (pmc.WorkingSetSize / 1048576, pmc.PrivateUsage / 1048576,
            _user32.GetGuiResources(proc, 0), _user32.GetGuiResources(proc, 1), handles.value)


def _memdebug_write(line):
    try:
        if os.path.isfile(MEMDEBUG_LOG) and os.path.getsize(MEMDEBUG_LOG) > 1_000_000:
            os.remove(MEMDEBUG_LOG)
        with open(MEMDEBUG_LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def memdebug_loop(stop_event, interval=300):
    import gc
    import tracemalloc
    tracemalloc.start(10)
    baseline = tracemalloc.take_snapshot()
    started = time.monotonic()
    _memdebug_write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  memdebug started (tray v{version})")
    while not stop_event.wait(interval):
        try:
            ws, private, gdi, user, handles = _process_counters()
            current, _peak = tracemalloc.get_traced_memory()
            _memdebug_write(
                f"{time.strftime('%H:%M:%S')}  +{(time.monotonic() - started) / 60:.0f} min  "
                f"working set {ws:.1f} MB | private {private:.1f} MB | python-traced {current / 1048576:.1f} MB | "
                f"GDI {gdi} | USER {user} | handles {handles} | threads {threading.active_count()} | "
                f"gc objects {len(gc.get_objects())}")
            for stat in tracemalloc.take_snapshot().compare_to(baseline, "lineno")[:5]:
                _memdebug_write(f"      {stat}")
        except Exception as e:
            _memdebug_write(f"      memdebug error: {e!r}")


def wait_for_taskbar(timeout=120):
    """At login the tray can start BEFORE Explorer has created the taskbar; registering the icon
    then fails and the process ends silently. Wait for the taskbar window first."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if _user32.FindWindowW("Shell_TrayWnd", None):
            return True
        time.sleep(1)
    return False


def already_running():
    """Only one tray icon at a time (named mutex)."""
    _kernel32.CreateMutexW(None, False, "Pinaltune.Tray.SingleInstance")
    return _kernel32.GetLastError() == 183  # ERROR_ALREADY_EXISTS


def _find_window(title_part):
    """HWND of the first visible window whose title contains title_part (0 when none)."""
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
        if title_part in buf.value:
            found.append(hwnd)
            return False
        return True

    try:
        _user32.EnumWindows(enum_proc, 0)
    except Exception:
        return 0
    return found[0] if found else 0


def force_foreground(hwnd):
    """Brings a window to the front WITH keyboard focus. Plain SetForegroundWindow is refused
    by Windows when the caller is a background program (the tray), so a window opened from the
    tray stayed behind and needed a manual click. The usual workaround: a tap on Alt (unlocks the
    foreground lock) and sharing the input queue of the current foreground window."""
    try:
        _user32.GetForegroundWindow.restype = ctypes.c_void_p
        if _user32.IsIconic(hwnd):
            _user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        current = _kernel32.GetCurrentThreadId()
        foreground = _user32.GetForegroundWindow()
        fg_thread = _user32.GetWindowThreadProcessId(ctypes.c_void_p(foreground), None) if foreground else 0
        _user32.keybd_event(0x12, 0, 0, 0)  # Alt down
        _user32.keybd_event(0x12, 0, 2, 0)  # Alt up
        attached = bool(fg_thread and fg_thread != current and _user32.AttachThreadInput(current, fg_thread, True))
        _user32.BringWindowToTop(ctypes.c_void_p(hwnd))
        _user32.SetForegroundWindow(ctypes.c_void_p(hwnd))
        if attached:
            _user32.AttachThreadInput(current, fg_thread, False)
    except Exception:
        pass


_icon_handles = {}  # (file, ICON_SMALL/BIG) -> HICON, see set_window_icon


def set_window_icon(hwnd, icon_name):
    """Gives a window (title bar + taskbar button) the icon icons/<icon_name>.
    Needed because the manager now opens in the default terminal (Windows Terminal), whose
    window shows the Terminal icon: the program itself can only set the icon of a classic console
    window, so the tray - which knows the window it just launched - does it from outside."""
    path = os.path.join(_BASE_DIR, "icons", icon_name)
    if not os.path.isfile(path):
        return
    try:
        _user32.LoadImageW.restype = ctypes.c_void_p
        _user32.LoadImageW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint,
                                       ctypes.c_int, ctypes.c_int, ctypes.c_uint]
        _user32.SendMessageW.restype = ctypes.c_void_p
        _user32.SendMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p]
        for which, cx, cy in ((0, 49, 50), (1, 11, 12)):  # ICON_SMALL / ICON_BIG: SM_CXSMICON.. / SM_CXICON..
            # Loaded ONCE per size and reused: a new HICON per window opened was never freed
            handle = _icon_handles.get((path, which))
            if not handle:
                handle = _user32.LoadImageW(None, path, 1, _user32.GetSystemMetrics(cx),
                                            _user32.GetSystemMetrics(cy), 0x0010)  # IMAGE_ICON, LR_LOADFROMFILE
                if handle:
                    _icon_handles[(path, which)] = handle
            if handle:
                _user32.SendMessageW(hwnd, 0x0080, which, handle)  # WM_SETICON
    except Exception:
        pass


def focus_when_ready(title_part, icon_name=None, timeout=15.0):
    """Waits (in a background thread) for the window that was just launched, gives it the
    Pinaltune icon and brings it to the front with the keyboard focus."""

    def worker():
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            hwnd = _find_window(title_part)
            if hwnd:
                if icon_name:
                    set_window_icon(hwnd, icon_name)
                force_foreground(hwnd)
                time.sleep(0.4)  # the window may reorder itself while it finishes opening
                if icon_name:
                    set_window_icon(hwnd, icon_name)  # again: the terminal may reset it while starting
                force_foreground(hwnd)
                return
            time.sleep(0.15)

    threading.Thread(target=worker, daemon=True).start()


def focus_open_manager():
    """If the manager window is already open, bring it to the front.
    Returns True when a window was found."""
    hwnd = _find_window(WINDOW_TITLE_PART)
    if not hwnd:
        return False
    force_foreground(hwnd)
    return True


def open_manager(icon=None, item=None):
    if focus_open_manager():
        return
    # Opens in the CLASSIC console window (conhost): there the program can set its own icon and
    # bold font; Windows Terminal would always show the Terminal icon.
    program, args = integration.classic_console(*integration.ui_command())
    # "open" (not "runas"): the manager runs as a normal user; only Update Windows / the ls shortcut ask for UAC.
    _user32.AllowSetForegroundWindow(0xFFFFFFFF)  # ASFW_ANY: the new window may take the focus
    ctypes.windll.shell32.ShellExecuteW(
        None, "open", program, args or None, integration.app_dir(), 1
    )
    focus_when_ready(WINDOW_TITLE_PART, "Eva_Icon_Main.ico")  # the new window opens in front, with the keyboard focus


def download_web_media(icon=None, item=None):
    """Opens the Download Web Media screen in its own (classic) console window. The app is started with
    --media, which asks for the links, offers the options and downloads. Downloading does not need
    admin, and the program no longer runs elevated, so there is no UAC prompt."""
    program, args = integration.classic_console(*integration.ui_command())
    _user32.AllowSetForegroundWindow(0xFFFFFFFF)
    focus_when_ready("Download Web Media", "Eva_Icon_Main.ico")  # waits for the prompt window and focuses it
    ctypes.windll.shell32.ShellExecuteW(
        None, "open", program, f"{args} --media".strip(), integration.app_dir(), 1
    )


def toggle_startup(icon, item):
    integration.toggle_autostart()
    icon.update_menu()


def toggle_stw(icon, item):
    try:
        stw_notifier.set_enabled(not stw_notifier.is_enabled())
    except OSError:
        pass  # settings file could not be written: the check mark keeps the real state
    icon.update_menu()


def show_daily_missions():
    """STW Daily Missions: reads today's missions and shows them as a notification (in the
    background, so the menu is never blocked)."""
    def work():
        try:
            missions = stw_notifier.fetch_missions()
            stw_notifier.notify(*stw_notifier.build_notification(missions))
        except Exception as e:
            log_exception("daily_missions")
            try:
                stw_notifier.notify("STW Daily Missions", f"Could not read the missions: {e}")
            except Exception:
                pass

    threading.Thread(target=work, daemon=True).start()


WM_RBUTTONUP = 0x0205


class TrayHooks:
    """What the custom menu (tray_ui.py) calls. They run in the tray UI thread and always read
    the real state, so changes made in the console show up the next time the menu opens."""

    icon = None

    def stw_enabled(self):
        return stw_notifier.is_enabled()

    def startup_enabled(self):
        return integration.is_autostart_enabled()

    def toggle_stw(self):
        try:
            stw_notifier.set_enabled(not stw_notifier.is_enabled())
        except OSError:
            pass  # settings file could not be written: the check mark keeps showing the real state

    def toggle_startup(self):
        try:
            integration.toggle_autostart()
        except OSError:
            pass

    def open_manager(self):
        open_manager()

    def download_video(self):
        download_web_media()

    def daily_missions(self):
        show_daily_missions()

    def exit(self):
        if self.icon is not None:
            self.icon.stop()


class TrayIcon(pystray.Icon):
    """Right click -> custom menu (tray_ui.py). Left click is left to pystray, which runs the
    default item ("Open Pinaltune"): no interface, it just opens Pinaltune. If the custom menu
    could not start, pystray's native menu is used (rebuilt on right click, so options changed
    in the console show the right check mark)."""

    ui = None

    def _on_notify(self, wparam, lparam):
        if lparam == WM_RBUTTONUP:
            if self.ui is not None and self.ui.ok:
                if self.ui.show_menu(tray_ui.cursor_pos()) is not False:
                    return
                log(f"custom menu unavailable, using the native one: {self.ui.error!r}")
            self.update_menu()
        return super()._on_notify(wparam, lparam)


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
    log(f"tray v{version} starting ({sys.executable})")
    threading.excepthook = lambda args: log(f"ERROR in thread {args.thread.name if args.thread else '?'}: {args.exc_value!r}")

    try:  # drops the registry keys / icon the old Windows-toast notification created
        stw_notifier.cleanup_legacy_toast()
    except Exception:
        pass

    if not wait_for_taskbar():
        log("taskbar not found after 120 s, trying anyway")

    try:  # if a cleaner tool removed one of the two startup methods, put it back
        integration.repair_autostart()
    except Exception:
        log_exception("repair_autostart")

    menu = pystray.Menu(
        pystray.MenuItem("Open Pinaltune", open_manager, default=True),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Download Web Media", download_web_media),
        pystray.MenuItem("STW Daily Missions", lambda icon, item: show_daily_missions()),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem(
            "Boot on Startup",
            toggle_startup,
            checked=lambda item: integration.is_autostart_enabled(),
        ),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Exit Tray", exit_tray),
    )

    base_icon = load_icon()
    hooks = TrayHooks()
    tray_icon = base_icon
    if tray_ui is not None:
        try:
            tray_icon = tray_ui.render_icon(base_icon, "online")  # green status dot
        except Exception:
            log_exception("render_icon")
    ui = None
    if tray_ui is not None:
        try:
            ui = tray_ui.TrayUI(hooks)
            if not ui.ok:
                log(f"custom menu unavailable, using the native one: {ui.error!r}")
        except Exception:
            log_exception("TrayUI")
    stop_stw = threading.Event()
    notifier_started = []
    if os.path.isfile(MEMDEBUG_FLAG):
        threading.Thread(target=memdebug_loop, args=(stop_stw,), daemon=True).start()

    def setup(icon):
        icon.visible = True
        log("icon visible")
        # STW Notifications: looks at the daily reset (only acts while the option is ON)
        if not notifier_started:
            notifier_started.append(True)
            threading.Thread(
                target=stw_notifier.daily_loop, args=(stw_notifier.notify, stop_stw), daemon=True
            ).start()

    # Registering the icon can still fail right after login (Explorer not ready): retry
    # a few times instead of ending silently.
    try:
        for attempt in range(1, 21):
            icon = TrayIcon("Pinaltune", tray_icon, f"Pinaltune v{version}", menu)
            icon.ui = ui
            hooks.icon = icon
            try:
                icon.run(setup=setup)
                break  # closed normally (Exit tray)
            except Exception:
                log_exception(f"icon.run (attempt {attempt})")
                time.sleep(3)
    finally:
        stop_stw.set()
        log("tray stopped")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        log_exception("main")
        raise

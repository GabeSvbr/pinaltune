r"""
Windows integration helpers for Pinaltune:
  - where the program files live (script mode or packaged .exe)
  - "Boot on startup" (HKCU Run key, no admin needed)
  - Desktop / Start Menu shortcuts (Start Menu entry can be pinned to the taskbar)
  - the "pinaltune" terminal command (shim folder added to the user PATH)
  - launching the tray helper without admin rights
  - full removal of Pinaltune from the machine

Always prefers the installed .exe files (%LOCALAPPDATA%\Pinaltune) over the
Python scripts, so the tray / shortcuts never open a "python" window.

Can also be called from build_exe.bat:
    py scripts\integration.py install-cli | remove-cli | disable-autostart | autostart-status | sac-status
"""

import ctypes
import os
import subprocess
import sys
import tempfile
import time

try:
    import winreg
except ImportError:  # not on Windows
    winreg = None

APP_NAME = "Pinaltune"
UI_EXE = "Pinaltune.exe"
TRAY_EXE = "PinaltuneTray.exe"
CLI_NAME = "pinaltune"
SAC_KEY = r"SYSTEM\CurrentControlSet\Control\CI\Policy"
SAC_VALUE = "VerifiedAndReputablePolicyState"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
# Windows keeps a second, hidden "approved" flag per startup entry (the Startup apps page of
# Settings / Task Manager). If it says "disabled", the Run entry is IGNORED at login.
APPROVED_KEY = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"
ENV_KEY = "Environment"

INSTALL_DIR = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), APP_NAME)
BIN_DIR = os.path.join(INSTALL_DIR, "bin")
SOURCE_DIR = os.path.join(INSTALL_DIR, "src")  # copy of the Python source (see use_source_mode)
CONFIG_DIR = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), APP_NAME)

_CREATE_NO_WINDOW = 0x08000000
_DETACHED_PROCESS = 0x00000008


def is_frozen():
    return bool(getattr(sys, "frozen", False))


def _project_dir():
    """Folder of the source code (main.py, tray.py, Sounds...)."""
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def app_dir():
    """Folder that holds the program (the .exe files).
    - packaged .exe        -> the folder of the running .exe
    - running from source  -> the installed folder if the .exe is installed there,
                              otherwise the project root"""
    if is_frozen():
        return os.path.dirname(os.path.abspath(sys.executable))
    if os.path.isfile(os.path.join(INSTALL_DIR, UI_EXE)):
        return INSTALL_DIR
    return _project_dir()


# ------------------------------------------------------------------ Smart App Control

def sac_state():
    """Windows Smart App Control: 'on' (blocks unsigned .exe files), 'evaluation'
    (not blocking yet), 'off' or 'unknown' (not detected)."""
    if winreg is None:
        return "unknown"
    try:
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE, SAC_KEY, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY
        ) as key:
            value, _ = winreg.QueryValueEx(key, SAC_VALUE)
    except OSError:
        return "unknown"
    return {0: "off", 1: "on", 2: "evaluation"}.get(value, "unknown")


def use_source_mode():
    """Smart App Control blocks unsigned programs such as Pinaltune.exe, but it allows
    the (signed) Python. While it is ON and the installed source copy exists, Pinaltune
    opens through Python instead of the .exe, so Smart App Control can stay on."""
    return (
        not is_frozen()
        and sac_state() == "on"
        and os.path.isfile(os.path.join(SOURCE_DIR, "main.py"))
    )


def powershell_exe():
    """Absolute path of Windows PowerShell (avoids resolving it through PATH)."""
    path = os.path.join(
        os.environ.get("SystemRoot", r"C:\Windows"),
        "System32", "WindowsPowerShell", "v1.0", "powershell.exe",
    )
    return path if os.path.isfile(path) else "powershell"


def _python(windowless):
    exe = sys.executable
    folder, name = os.path.split(exe)
    wanted = "pythonw.exe" if windowless else "python.exe"
    candidate = os.path.join(folder, wanted)
    if name.lower() in ("python.exe", "pythonw.exe") and os.path.isfile(candidate):
        return candidate
    return exe


def classic_console(program, args=""):
    """Wraps a command so it opens in the CLASSIC console window (conhost.exe) instead of the
    default terminal (Windows Terminal). Only the classic window lets the program give itself its
    own icon (Windows Terminal always shows its own icon), and it is where the bold-font fix
    works. Returns (program, args) unchanged when conhost.exe is not found."""
    conhost = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "conhost.exe")
    if not os.path.isfile(conhost):
        return program, args
    return conhost, " ".join(part for part in (f'"{program}"', args) if part)


def ui_command():
    """(program, arguments) that opens the Pinaltune console UI.
    Uses Pinaltune.exe whenever it exists; the Python script is only a fallback."""
    if use_source_mode():
        return _python(False), f'"{os.path.join(SOURCE_DIR, "main.py")}"'
    exe = os.path.join(app_dir(), UI_EXE)
    if is_frozen() or os.path.isfile(exe):
        return exe, ""
    return _python(False), f'"{os.path.join(_project_dir(), "main.py")}"'


def youtube_command_line():
    """Full command line that opens the 'Download Youtube Video' prompt (main app, --youtube)."""
    program, args = ui_command()
    return " ".join(part for part in (f'"{program}"', args, "--youtube") if part)


def tray_command():
    """(program, arguments) that starts the tray helper.
    Uses PinaltuneTray.exe whenever it exists; the Python script is only a fallback."""
    if use_source_mode():
        return _python(True), f'"{os.path.join(SOURCE_DIR, "tray.py")}"'
    exe = os.path.join(app_dir(), TRAY_EXE)
    if is_frozen() or os.path.isfile(exe):
        return exe, ""
    return _python(True), f'"{os.path.join(_project_dir(), "tray.py")}"'


def icon_file():
    """Best icon for shortcuts."""
    exe = os.path.join(app_dir(), UI_EXE)
    if os.path.isfile(exe):
        return exe + ",0"
    path = os.path.join(_project_dir(), "icons", "Eva_Icon_Main.ico")
    return path if os.path.isfile(path) else ""


# ------------------------------------------------------------------ boot on startup

def _run_value():
    program, args = tray_command()
    return f'"{program}" {args}'.strip()


def _approved_state():
    """None when Windows has no 'approved' flag for the entry, else True (enabled) / False
    (disabled in Settings > Startup apps, Task Manager, or by Windows itself)."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, APPROVED_KEY, 0, winreg.KEY_READ) as key:
            data, _ = winreg.QueryValueEx(key, APP_NAME)
        return not (data and data[0] & 1)  # first byte: 02 / 06 = enabled, 03 = disabled
    except OSError:
        return None


# Boot on startup uses TWO independent methods, so one tool that cleans the other cannot stop it
# (a Windows "tweaker" removed the HKCU Run entry of Steam and Pinaltune, while programs that start
# through Task Scheduler kept working):
#   1. the HKCU Run entry (+ the "approved" flag)     2. a Task Scheduler task "At log on"
# Both start the same tray; the tray allows only one instance, so running twice is harmless.

TASK_NAME = "Pinaltune Tray"
TASK_TREE_KEY = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Schedule\TaskCache\Tree" + "\\" + TASK_NAME
_task_cache = {"time": 0.0, "value": False}


def _schtasks(*args):
    """Runs schtasks.exe. Returns (success, text)."""
    try:
        result = subprocess.run(
            ["schtasks", *args], capture_output=True, text=True,
            creationflags=_CREATE_NO_WINDOW, timeout=30,
        )
        return result.returncode == 0, (result.stdout + result.stderr).strip()
    except Exception as e:
        return False, str(e)


def task_exists():
    """True when the logon task exists. Reads the registry (instant, the menu asks on every key
    press); only if that is not readable, asks schtasks and remembers the answer for a few seconds."""
    if winreg is None:
        return False
    try:
        winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, TASK_TREE_KEY, 0,
                       winreg.KEY_READ | winreg.KEY_WOW64_64KEY).Close()
        return True
    except FileNotFoundError:
        return False
    except OSError:
        pass
    now = time.monotonic()
    if now - _task_cache["time"] > 5:
        _task_cache.update(time=now, value=_schtasks("/query", "/tn", TASK_NAME)[0])
    return _task_cache["value"]


def _task_xml():
    from xml.sax.saxutils import escape

    user = f"{os.environ.get('USERDOMAIN', '')}\\{os.environ.get('USERNAME', '')}".strip("\\")
    program, args = tray_command()
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>Starts the Pinaltune tray icon when you log in.</Description></RegistrationInfo>
  <Triggers>
    <LogonTrigger>
      <Enabled>true</Enabled>
      <UserId>{escape(user)}</UserId>
      <Delay>PT15S</Delay>
    </LogonTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <UserId>{escape(user)}</UserId>
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>true</StartWhenAvailable>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <RestartOnFailure><Interval>PT1M</Interval><Count>3</Count></RestartOnFailure>
    <Enabled>true</Enabled>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{escape(program)}</Command>
      <Arguments>{escape(args)}</Arguments>
      <WorkingDirectory>{escape(app_dir())}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"""


def create_task():
    """Creates (or replaces) the logon task for the current user, running with NORMAL rights.
    Returns True on success. Without admin it can be refused on some PCs (see enable_autostart)."""
    os.makedirs(CONFIG_DIR, exist_ok=True)
    path = os.path.join(CONFIG_DIR, "tray_task.xml")
    try:
        with open(path, "w", encoding="utf-16") as f:
            f.write(_task_xml())
        ok, _ = _schtasks("/create", "/tn", TASK_NAME, "/xml", path, "/f")
        return ok
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def delete_task():
    """Removes the logon task. True when it is gone."""
    if not task_exists():
        return True
    _schtasks("/delete", "/tn", TASK_NAME, "/f")
    _task_cache["time"] = 0.0
    return not task_exists()


def _approved_state():
    """None when Windows has no 'approved' flag for the entry, else True (enabled) / False
    (disabled in Settings > Startup apps, Task Manager, or by Windows itself)."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, APPROVED_KEY, 0, winreg.KEY_READ) as key:
            data, _ = winreg.QueryValueEx(key, APP_NAME)
        return not (data and data[0] & 1)  # first byte: 02 / 06 = enabled, 03 = disabled
    except OSError:
        return None


def _run_entry_works():
    """True when the HKCU Run entry exists AND Windows will really run it."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_READ) as key:
            winreg.QueryValueEx(key, APP_NAME)
    except OSError:
        return False
    return _approved_state() is not False


def _write_run_entry():
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, _run_value())
    # also clear a leftover "disabled" flag: with it Windows silently skips the entry at login
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, APPROVED_KEY, 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_BINARY, bytes([2]) + bytes(11))


def is_autostart_enabled():
    """True when ANY of the two methods will start the tray at login."""
    if winreg is None:
        return False
    return _run_entry_works() or task_exists()


def enable_autostart():
    if winreg is None:
        return False
    _write_run_entry()
    if not create_task():
        # Some PCs only allow creating a logon task as Administrator: ask once (UAC), just for this
        import elevate
        if not elevate.is_admin():
            elevate.run_elevated("autostart-on")
    return True


def disable_autostart():
    if winreg is None:
        return False
    for subkey in (RUN_KEY, APPROVED_KEY):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, subkey, 0, winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, APP_NAME)
        except OSError:
            pass
    if not delete_task():
        import elevate  # a task created as Administrator can only be removed as Administrator
        if not elevate.is_admin():
            elevate.run_elevated("autostart-off")
    return True


def repair_autostart():
    """Called by the tray every time it starts: if Boot on startup is ON but one of the two
    methods was removed (by a cleaner / tweaker tool), it puts it back, silently."""
    if winreg is None:
        return
    run_ok, task_ok = _run_entry_works(), task_exists()
    if task_ok and not run_ok and _approved_state() is None:
        _write_run_entry()  # the Run entry vanished (no "disabled" flag): restore it
    elif run_ok and not task_ok:
        create_task()       # also covers upgrades from older versions (Run entry only)


def autostart_report():
    """Text that explains why 'Boot on startup' might not work (python integration.py autostart-status)."""
    lines = []
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_READ) as key:
            value, _ = winreg.QueryValueEx(key, APP_NAME)
        lines.append(f"Run entry          : {value}")
        path = value.split('"')[1] if value.startswith('"') else value.split(" ")[0]
        lines.append(f"Program exists     : {os.path.isfile(path)}  ({path})")
    except OSError:
        lines.append("Run entry          : (none)")
    state = _approved_state()
    lines.append("Windows approval   : " + {None: "no flag (ok)", True: "enabled", False: "DISABLED (Settings > Apps > Startup)"}[state])
    lines.append(f"Logon task         : {'present' if task_exists() else '(none)'}  ({TASK_NAME})")
    lines.append(f"Boot on startup    : {'ON' if is_autostart_enabled() else 'OFF'}")
    lines.append(f"Smart App Control  : {sac_state()}")
    lines.append(f"Tray running now   : {is_tray_running()}")
    lines.append(f"Tray log           : {os.path.join(CONFIG_DIR, 'tray.log')}")
    return "\n".join(lines)


def toggle_autostart():
    """Flips the setting and returns the new state (True = boots with Windows)."""
    if is_autostart_enabled():
        disable_autostart()
        return False
    enable_autostart()
    return True


# ------------------------------------------------------------------ shortcuts

def _ps_quote(value):
    return "'" + value.replace("'", "''") + "'"


def create_shortcuts():
    """Creates the Desktop and Start Menu shortcuts (one PowerShell for both).
    Returns the created paths."""
    target, arguments = ui_command()
    icon = icon_file()

    ps = f"""
$W = New-Object -ComObject WScript.Shell
foreach ($f in 'Desktop','Programs') {{
    $lnk = Join-Path $W.SpecialFolders($f) 'Pinaltune.lnk'
    $s = $W.CreateShortcut($lnk)
    $s.TargetPath = {_ps_quote(target)}
    $s.Arguments = {_ps_quote(arguments)}
    $s.WorkingDirectory = {_ps_quote(app_dir())}
"""
    if icon:
        ps += f"    $s.IconLocation = {_ps_quote(icon)}\n"
    ps += """    $s.Description = 'Pinaltune'
    $s.Save()
    Write-Output $lnk
}
"""
    result = subprocess.run(
        [powershell_exe(), "-NoProfile", "-Command", ps],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "PowerShell failed")
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def remove_shortcuts():
    """Deletes the Desktop and Start Menu shortcuts. Returns the removed paths."""
    ps = """
$W = New-Object -ComObject WScript.Shell
foreach ($f in 'Desktop','Programs') {
    $p = Join-Path $W.SpecialFolders($f) 'Pinaltune.lnk'
    if (Test-Path -LiteralPath $p) { Remove-Item -LiteralPath $p -Force; Write-Output $p }
}
"""
    result = subprocess.run(
        [powershell_exe(), "-NoProfile", "-Command", ps],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        creationflags=_CREATE_NO_WINDOW,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "PowerShell failed")
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


# ------------------------------------------------------------------ "pinaltune" terminal command

def _norm(path):
    return os.path.normcase(os.path.normpath(os.path.expandvars(path.strip().strip('"'))))


def _broadcast_env_change():
    """Tells Windows the environment changed so NEW terminals see the new PATH."""
    try:
        result = ctypes.c_long()
        ctypes.windll.user32.SendMessageTimeoutW(
            0xFFFF, 0x001A, 0, "Environment", 0x0002, 5000, ctypes.byref(result)
        )
    except Exception:
        pass


def _read_user_path():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, ENV_KEY, 0, winreg.KEY_READ) as key:
            value, kind = winreg.QueryValueEx(key, "Path")
            return value, kind
    except OSError:
        return "", winreg.REG_EXPAND_SZ


def _write_user_path(value, kind):
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, ENV_KEY, 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, "Path", 0, kind, value)
    _broadcast_env_change()


# 'start' (ShellExecute) lets cmd launch an exe that asks for admin. This file is a .cmd, which
# Smart App Control does not block; with Smart App Control ON (registry value 0x1) it starts
# the installed Python copy instead of the unsigned .exe.
_SHIM_TEXT = r'''@echo off
set "SAC="
for /f "tokens=3" %%a in ('reg query "HKLM\SYSTEM\CurrentControlSet\Control\CI\Policy" /v VerifiedAndReputablePolicyState 2^>nul ^| find "REG_DWORD"') do set "SAC=%%a"
if "%SAC%"=="0x1" goto source
start "" "%~dp0..\@UI_EXE@" %*
exit /b
:source
if exist "%~dp0..\src\main.py" (
  start "" py -3 "%~dp0..\src\main.py" %*
) else (
  start "" "%~dp0..\@UI_EXE@" %*
)
'''


def is_cli_installed():
    if winreg is None:
        return False
    value, _ = _read_user_path()
    return any(_norm(p) == _norm(BIN_DIR) for p in value.split(";") if p.strip())


def install_cli_command():
    """Makes typing 'pinaltune' in any terminal open Pinaltune.
    Creates bin\\pinaltune.cmd next to the installed .exe and adds that folder to the
    user PATH (new terminals pick it up). Returns the shim path."""
    if winreg is None:
        raise RuntimeError("only available on Windows")

    os.makedirs(BIN_DIR, exist_ok=True)
    shim = os.path.join(BIN_DIR, CLI_NAME + ".cmd")
    with open(shim, "w", encoding="ascii", newline="") as f:
        f.write(_SHIM_TEXT.replace("\r\n", "\n").replace("\n", "\r\n").replace("@UI_EXE@", UI_EXE))

    value, kind = _read_user_path()
    entries = [p for p in value.split(";") if p.strip()]
    if not any(_norm(p) == _norm(BIN_DIR) for p in entries):
        entries.append(BIN_DIR)
        _write_user_path(";".join(entries), kind)
    return shim


def remove_cli_command():
    """Removes the shim folder from the user PATH. Returns True if something changed."""
    if winreg is None:
        return False
    value, kind = _read_user_path()
    entries = [p for p in value.split(";") if p.strip()]
    kept = [p for p in entries if _norm(p) != _norm(BIN_DIR)]
    if len(kept) == len(entries):
        return False
    _write_user_path(";".join(kept), kind)
    return True


# ------------------------------------------------------------------ tray launcher

def launch_tray():
    """Starts the tray helper without admin rights, even when called from an
    elevated process (explorer.exe starts it with the normal user token)."""
    program, args = tray_command()
    if not args:  # .exe
        if not os.path.isfile(program):
            return False
        subprocess.Popen(["explorer.exe", program])
        return True
    subprocess.Popen(
        [program, args.strip('"')],
        creationflags=_DETACHED_PROCESS | _CREATE_NO_WINDOW,
        close_fds=True,
    )
    return True


def is_tray_running():
    """True while the tray helper is running (it holds a named mutex)."""
    try:
        k32 = ctypes.windll.kernel32
        k32.OpenMutexW.restype = ctypes.c_void_p
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        handle = k32.OpenMutexW(0x00100000, False, "Pinaltune.Tray.SingleInstance")  # SYNCHRONIZE
        if handle:
            k32.CloseHandle(handle)
            return True
    except Exception:
        pass
    return False


def stop_tray():
    """Closes every running PinaltuneTray.exe."""
    subprocess.run(
        ["taskkill", "/f", "/im", TRAY_EXE],
        capture_output=True, creationflags=_CREATE_NO_WINDOW,
    )


# ------------------------------------------------------------------ full removal

def removal_targets():
    """(folders, files) that 'Delete Pinaltune' will remove. Only things that exist.
    The source-code folder is never touched; an .exe running from a folder that is
    NOT the install folder (e.g. Downloads) is removed file by file, never the folder."""
    dirs = [INSTALL_DIR, CONFIG_DIR]
    files = []
    if is_frozen():
        here = app_dir()
        if _norm(here) != _norm(INSTALL_DIR):
            files += [os.path.join(here, UI_EXE), os.path.join(here, TRAY_EXE)]
            dirs.append(os.path.join(here, "_internal"))  # the .exe's own runtime folder
    return [d for d in dirs if os.path.isdir(d)], [f for f in files if os.path.isfile(f)]


def schedule_removal(dirs, files):
    """Deletes folders/files AFTER this process exits (a running .exe can't delete
    itself). Starts a hidden helper that retries for ~30s and then deletes itself."""
    def q(path):
        return '"' + path.replace("%", "%%") + '"'

    lines = ["@echo off", 'cd /d "%TEMP%"', "set tries=0", ":retry"]
    for d in dirs:
        lines.append(f"if exist {q(d)} rmdir /s /q {q(d)} >nul 2>&1")
    for f in files:
        lines.append(f"if exist {q(f)} del /f /q {q(f)} >nul 2>&1")
    lines.append("set pending=")
    for d in dirs:
        lines.append(f"if exist {q(d)} set pending=1")
    for f in files:
        lines.append(f"if exist {q(f)} set pending=1")
    lines += [
        "if not defined pending goto done",
        "set /a tries+=1",
        "if %tries% geq 30 goto done",
        "ping -n 2 127.0.0.1 >nul",
        "goto retry",
        ":done",
        '(goto) 2>nul & del "%~f0"',
    ]

    temp = tempfile.gettempdir()
    bat = os.path.join(temp, f"pinaltune_cleanup_{os.getpid()}.bat")
    # cmd.exe reads .bat files with the console (OEM) code page
    with open(bat, "w", encoding="oem" if os.name == "nt" else "utf-8", newline="") as f:
        f.write("\r\n".join(lines) + "\r\n")

    os.chdir(temp)  # never keep the folder we're about to delete as working directory
    subprocess.Popen(
        ["cmd.exe", "/c", bat],
        cwd=temp,
        creationflags=_DETACHED_PROCESS | _CREATE_NO_WINDOW,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        close_fds=True,
    )


# ------------------------------------------------------------------ command line (build_exe.bat)

if __name__ == "__main__":
    action = sys.argv[1] if len(sys.argv) > 1 else ""
    try:
        if action == "install-cli":
            print(f"    command '{CLI_NAME}' installed: {install_cli_command()}")
        elif action == "remove-cli":
            remove_cli_command()
            print(f"    command '{CLI_NAME}' removed")
        elif action == "sac-status":
            state = sac_state()
            if state == "on":
                print("    Smart App Control: ON - it blocks unsigned .exe files like Pinaltune.exe.")
                print("    The 'pinaltune' command (and shortcuts made from it) will open the Python version.")
            elif state == "evaluation":
                print("    Smart App Control: evaluation mode - nothing is blocked yet.")
                print("    If it turns ON, the 'pinaltune' command switches to the Python version by itself.")
            else:
                print(f"    Smart App Control: {state} - Pinaltune.exe will be used.")
        elif action == "autostart-status":
            print(autostart_report())
        elif action == "disable-autostart":
            disable_autostart()
            print("    boot on startup: OFF")
        else:
            print("usage: integration.py install-cli | remove-cli | disable-autostart | autostart-status | sac-status")
            sys.exit(2)
    except Exception as exc:
        print(f"    [error] {exc}")
        sys.exit(1)

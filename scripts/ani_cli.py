import os
import audio
import sys
import shutil
import subprocess
import winsound
import termutil
import theme

# The 'ps1' folder sits next to main.py (one level above 'scripts'),
# or inside the packaged .exe when frozen with PyInstaller.
_BASE_DIR = getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ANI_CLI_PS1 = os.path.join(_BASE_DIR, "ps1", "ani-cli.ps1")
SOUNDS_DIR = os.path.join(_BASE_DIR, "Sounds")


def clear_console():
    termutil.clear()


def bar():
    print(theme.bar_line())


def play_sound(filename):
    """Play a sound file from the Sounds directory"""
    path = os.path.join(SOUNDS_DIR, filename)
    if not os.path.exists(path):
        return
    try:
        audio.play(path)
    except Exception:
        pass


def confirmation():
    input("     \033[32mcontinue...\033[0m")
    play_sound("menu_back.wav")


def play_completion():
    path = os.path.join(SOUNDS_DIR, "completion.wav")
    if not os.path.exists(path):
        return
    try:
        audio.play(path)
    except Exception:
        pass


def run_ani_cli():
    """Launches the ani-cli.ps1 installer/manager in an interactive PowerShell session."""
    clear_console()
    print(theme.header("----< Install/Manage ani-cli >----"))

    if not os.path.exists(ANI_CLI_PS1):
        print(f"\033[31m[error] script not found: {ANI_CLI_PS1}\033[0m")
        confirmation()
        return

    try:
        subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-ExecutionPolicy", "Bypass",
                "-File", ANI_CLI_PS1,
            ],
            check=False,
        )
        play_completion()
    except FileNotFoundError:
        print("\033[31m[error] PowerShell not found on this system.\033[0m")
    except Exception as e:
        print(f"\033[31m[error] failed to run ani-cli.ps1: {e}\033[0m")

    bar()
    confirmation()


def _scoop_root():
    return os.environ.get("SCOOP") or os.path.join(os.path.expanduser("~"), "scoop")


def _shims_dir():
    return os.path.join(_scoop_root(), "shims")


def _path_with_tools():
    """PATH for ani-cli: scoop's shims + Git Bash first, so a program that was installed a
    moment ago (or never reached this process's PATH) is still found."""
    extra = [_shims_dir(), os.path.join(_scoop_root(), "apps", "git", "current", "bin")]
    return os.pathsep.join([p for p in extra if os.path.isdir(p)] + [os.environ.get("PATH", "")])


def find_ani_cli():
    """Path of the ani-cli that is ALREADY installed on Windows (PATH or scoop), or None.
    Pinaltune never needs its own copy: a new Pinaltune version reuses this one."""
    path = _path_with_tools()
    for name in ("ani-cli", "ani-cli.cmd", "ani-cli.bat", "ani-cli.exe"):
        found = shutil.which(name, path=path)
        if found:
            return found
    return None


def find_vlc():
    """Path of vlc.exe when VLC is installed (Program Files, per-user, scoop, registry), else None."""
    candidates = [
        os.path.join(os.environ.get("ProgramFiles", ""), "VideoLAN", "VLC", "vlc.exe"),
        os.path.join(os.environ.get("ProgramFiles(x86)", ""), "VideoLAN", "VLC", "vlc.exe"),
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "VideoLAN", "VLC", "vlc.exe"),
        os.path.join(_scoop_root(), "apps", "vlc", "current", "vlc.exe"),
    ]
    for c in candidates:
        if c and os.path.isfile(c):
            return c
    try:
        import winreg
        for hive, sub in ((winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\VideoLAN\VLC"),
                          (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\VideoLAN\VLC"),
                          (winreg.HKEY_CURRENT_USER, r"SOFTWARE\VideoLAN\VLC")):
            try:
                with winreg.OpenKey(hive, sub) as key:
                    folder = winreg.QueryValueEx(key, "InstallDir")[0]
                exe = os.path.join(folder, "vlc.exe")
                if os.path.isfile(exe):
                    return exe
            except OSError:
                continue
    except ImportError:
        pass
    return None


def _run_ps1(action):
    """Runs ani-cli.ps1 without its menu. Returns the exit code (None when it could not start)."""
    try:
        return subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
             "-File", ANI_CLI_PS1, "-Action", action],
            check=False,
        ).returncode
    except Exception as e:
        print(f"\033[31m[error] could not run ani-cli.ps1: {e}\033[0m")
        return None


def ensure_vlc():
    """ani-cli plays through VLC ("Program vlc.exe not found" otherwise). Installs VLC when it is
    missing and links it to ani-cli. Does nothing when everything is already in place."""
    if find_vlc() and os.path.isfile(os.path.join(_shims_dir(), "vlc.exe")):
        return True
    print(f"{theme.ansi()}>>  VLC is not set up for ani-cli, fixing it...\033[0m")
    print()
    ok = _run_ps1("ensure-vlc") == 0
    print()
    return ok and find_vlc() is not None


def open_ani_cli():
    """Runs the ani-cli that is already installed on Windows. If VLC is missing it is installed
    first; if ani-cli itself is missing it offers to install it (nothing is reinstalled otherwise)."""
    clear_console()
    print(theme.header("----< ani-cli >----"))
    print()

    if find_ani_cli() is None:
        print("\033[31m[error] ani-cli is not installed on this PC.\033[0m")
        print()
        answer = input("     Install it now? (\033[32my\033[0m/n): ").strip().lower()
        if answer not in ("y", "yes", "s", "sim"):
            return
        if not os.path.exists(ANI_CLI_PS1):
            print(f"\033[31m[error] script not found: {ANI_CLI_PS1}\033[0m")
            confirmation()
            return
        _run_ps1("install")
        clear_console()
        if find_ani_cli() is None:
            print("\033[31m[error] ani-cli is still not available. Try Setup Options >> Install/Manage ani-cli.\033[0m")
            confirmation()
            return

    if not ensure_vlc():
        print("\033[31m[error] VLC could not be installed automatically.\033[0m")
        print("\033[1;33mInstall it from https://www.videolan.org/vlc/ and open ani-cli again.\033[0m")
        confirmation()
        return

    env = os.environ.copy()
    env["PATH"] = _path_with_tools()
    # scoop's ani-cli.bat shim already adds "-v" (VLC); with only the .cmd we add it ourselves
    command = "ani-cli" if os.path.isfile(os.path.join(_shims_dir(), "ani-cli.bat")) else "ani-cli -v"

    clear_console()
    try:
        subprocess.run(command, shell=True, env=env)
    except Exception as e:
        print(f"\033[31m[error] failed to run ani-cli: {e}\033[0m")
        confirmation()

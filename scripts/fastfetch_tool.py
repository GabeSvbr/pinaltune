"""
Finds, installs and runs fastfetch.

Why this exists: the old code only tried `winget install`, printed only stderr (winget
writes its errors to stdout, so the message was blank), and then rebuilt the whole PATH
through PowerShell. On a PC without winget, with the Microsoft Store source unreachable,
or with PowerShell blocked, "install automatically" simply failed.

Now, in order:
  1. use fastfetch if it is already installed (PATH, Pinaltune's own copy, or winget's folders);
  2. download the official portable zip from GitHub into %LOCALAPPDATA%\\Pinaltune\\tools
     (no winget, no admin, no PATH change - Pinaltune runs it by its full path);
  3. winget (from the "winget" source only), showing winget's real error output if it fails.
Everything runs hidden (no console window flashes).

fastfetch.exe is not code-signed, so Windows Smart App Control or an antivirus can refuse to
run it. Callers then fall back to builtin_info, which needs no .exe at all.
"""

import glob
import io
import json
import os
import platform
import re
import shutil
import subprocess
import urllib.request
import zipfile

import integration

TOOLS_DIR = os.path.join(integration.INSTALL_DIR, "tools", "fastfetch")
EXE = "fastfetch.exe"
RELEASE_URL = "https://github.com/fastfetch-cli/fastfetch/releases/latest/download/fastfetch-windows-{arch}.zip"
WINGET_ID = "Fastfetch-cli.Fastfetch"

_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")


class FastfetchError(Exception):
    """A problem finding/installing/running fastfetch, with a message fit to show the user."""


# ------------------------------------------------------------------ finding

def _candidates():
    found = shutil.which("fastfetch")
    if found:
        yield found
    yield os.path.join(TOOLS_DIR, EXE)
    for base in (os.environ.get("LOCALAPPDATA"), os.environ.get("ProgramFiles")):
        if not base:
            continue
        yield os.path.join(base, "Microsoft", "WinGet", "Links", EXE)   # per-user winget
        yield os.path.join(base, "WinGet", "Links", EXE)                # machine-wide winget
        yield from glob.glob(os.path.join(base, "Microsoft", "WinGet", "Packages", "Fastfetch-cli.Fastfetch_*", EXE))
        yield from glob.glob(os.path.join(base, "WinGet", "Packages", "Fastfetch-cli.Fastfetch_*", EXE))


def find():
    """Path of an installed fastfetch.exe, or None."""
    for candidate in _candidates():
        if os.path.isfile(candidate):
            return candidate
    return None


# ------------------------------------------------------------------ running

def run(path, args, timeout=60):
    """Runs fastfetch hidden and returns its output as text (colors stripped)."""
    try:
        process = subprocess.run(
            [path, *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=timeout, creationflags=_NO_WINDOW,
        )
    except subprocess.TimeoutExpired:
        raise FastfetchError("fastfetch took too long to answer")
    except OSError as e:
        hint = ""
        if getattr(e, "winerror", None) == 4551 or "Application Control" in str(e):
            hint = " Windows Smart App Control blocked it (fastfetch.exe is not signed)."
        elif isinstance(e, FileNotFoundError):
            hint = " The file is gone - an antivirus may have removed it."
        raise FastfetchError(f"could not start fastfetch: {e}.{hint}") from e

    if process.returncode != 0:
        detail = (process.stderr or process.stdout).strip()[:300]
        raise FastfetchError(f"fastfetch exited with code {process.returncode}: {detail}")
    return _ANSI.sub("", process.stdout)


def get_json(path, modules):
    """Output of the given modules ("GPU", "CPU:GPU"...) as {module type: result}."""
    raw = run(path, ["--format", "json", "--structure", modules])
    try:
        data = json.loads(raw)
    except ValueError as e:
        raise FastfetchError(f"fastfetch returned data that is not JSON: {e}") from e
    return {entry.get("type"): entry.get("result") for entry in data if isinstance(entry, dict)}


# ------------------------------------------------------------------ installing

def _asset_arch():
    machine = platform.machine().lower()
    if machine in ("amd64", "x86_64"):
        return "amd64"
    if machine in ("arm64", "aarch64"):
        return "aarch64"
    return None  # fastfetch publishes no 32-bit Windows build


def _safe_extract(archive, destination):
    """Extracts a zip, refusing any entry that would land outside `destination`."""
    root = os.path.realpath(destination)
    for name in archive.namelist():
        target = os.path.realpath(os.path.join(root, name))
        if target != root and not target.startswith(root + os.sep):
            raise FastfetchError(f"the zip contains an unsafe path ({name})")
    archive.extractall(root)


def _install_from_github(log):
    arch = _asset_arch()
    if arch is None:
        raise FastfetchError(f"no official fastfetch build for this processor ({platform.machine()})")

    url = RELEASE_URL.format(arch=arch)
    log(f"Downloading fastfetch-windows-{arch}.zip from GitHub...")
    try:
        request = urllib.request.Request(url, headers={"User-Agent": "Pinaltune"})
        with urllib.request.urlopen(request, timeout=60) as response:
            data = response.read()
    except Exception as e:
        raise FastfetchError(f"download failed ({e})") from e

    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as e:
        raise FastfetchError("the downloaded file is not a valid zip") from e
    if EXE not in archive.namelist():
        raise FastfetchError(f"{EXE} is not inside the downloaded zip")

    # Unpack beside the final folder first, so a failure never leaves a half-installed copy
    os.makedirs(os.path.dirname(TOOLS_DIR), exist_ok=True)
    staging = f"{TOOLS_DIR}.new{os.getpid()}"
    shutil.rmtree(staging, ignore_errors=True)
    try:
        _safe_extract(archive, staging)
        shutil.rmtree(TOOLS_DIR, ignore_errors=True)
        os.replace(staging, TOOLS_DIR)
    except OSError as e:
        raise FastfetchError(f"could not save fastfetch into {TOOLS_DIR} ({e})") from e
    finally:
        shutil.rmtree(staging, ignore_errors=True)

    return os.path.join(TOOLS_DIR, EXE)


def _tail(text, lines=3):
    """Last meaningful lines of a program's output (drops progress bars and spinners)."""
    useful = [
        line.strip() for line in text.replace("\r", "\n").splitlines()
        if re.search(r"[A-Za-z0-9]{3}", line)
    ]
    return " | ".join(useful[-lines:])


def _install_with_winget(log):
    winget = shutil.which("winget")
    if not winget:
        fallback = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WindowsApps", "winget.exe")
        winget = fallback if os.path.isfile(fallback) else None
    if not winget:
        raise FastfetchError("winget is not available on this Windows")

    log("Trying winget...")
    try:
        process = subprocess.run(
            [winget, "install", "-e", "--id", WINGET_ID, "--source", "winget", "--silent",
             "--disable-interactivity", "--accept-source-agreements", "--accept-package-agreements"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=300, creationflags=_NO_WINDOW,
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        raise FastfetchError(f"could not run winget ({e})") from e

    # Even a non-zero exit code can mean "already installed": look for the file anyway
    path = find()
    if path:
        return path
    detail = _tail((process.stdout or "") + "\n" + (process.stderr or ""))
    raise FastfetchError(f"winget exit code {process.returncode}" + (f" - {detail}" if detail else ""))


def ensure(log=print):
    """Returns the path of a working fastfetch.exe, installing it if needed.
    Raises FastfetchError (message ready to show) when that is not possible."""
    path = find()
    if path:
        return path

    log("Fastfetch not found - installing it automatically...")
    problems = []
    for name, installer in (("GitHub download", _install_from_github), ("winget", _install_with_winget)):
        try:
            path = installer(log)
            run(path, ["--version"], timeout=20)  # proves it really starts (antivirus / app control)
            log("Fastfetch installed.")
            return path
        except FastfetchError as e:
            problems.append(f"{name}: {e}")
            log(f"{name} did not work: {e}")

    raise FastfetchError(
        "could not install fastfetch automatically.\n  - " + "\n  - ".join(problems) +
        f"\n  Manual option: unzip fastfetch-windows-amd64.zip from "
        f"github.com/fastfetch-cli/fastfetch/releases into  {TOOLS_DIR}"
    )


# ------------------------------------------------------------------ uninstalling

def _winget_path():
    winget = shutil.which("winget")
    if winget:
        return winget
    fallback = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WindowsApps", "winget.exe")
    return fallback if os.path.isfile(fallback) else None


def uninstall(log=print):
    """Uninstalls fastfetch with winget, then removes Pinaltune's own portable copy (if any).
    Returns True when fastfetch is no longer found. Raises FastfetchError (message ready to show)."""
    winget = _winget_path()
    if not winget:
        raise FastfetchError("winget is not available on this Windows")

    log("Uninstalling fastfetch with winget...")
    try:
        process = subprocess.run(
            [winget, "uninstall", "-e", "--id", WINGET_ID, "--silent",
             "--disable-interactivity", "--accept-source-agreements"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=300, creationflags=_NO_WINDOW,
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        raise FastfetchError(f"could not run winget ({e})") from e

    winget_failed = process.returncode != 0
    detail = _tail((process.stdout or "") + "\n" + (process.stderr or ""))
    if winget_failed:
        log(f"winget: {detail or 'exit code ' + str(process.returncode)}")

    if os.path.isdir(TOOLS_DIR):
        shutil.rmtree(TOOLS_DIR, ignore_errors=True)
        log("Removed Pinaltune's own copy of fastfetch.")

    if find():
        raise FastfetchError("fastfetch is still installed (another copy is in the PATH). "
                             "Remove it manually: " + find())
    return True

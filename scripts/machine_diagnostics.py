"""
Machine Diagnostics: checks the PC, runs fastfetch in the background and builds a
report that is copied to the clipboard (paste with Ctrl+V).

The checks are small pure functions (easy to test); the collectors that read Windows
data are separate and never raise - a check that cannot run just says so.
"""

import os
import re
import shutil
import subprocess
from collections import namedtuple
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import builtin_info
import fastfetch_tool
import integration

OK, WARN, INFO = "OK", "WARN", "INFO"
Check = namedtuple("Check", "status label detail")

# Modules of the system block. No Title (user@PC) and no LocalIP: the report is meant to be
# pasted in chats / support forums, so it carries no username or network address.
TEXT_MODULES = "OS:Host:Board:BIOS:Kernel:Uptime:CPU:GPU:Memory:Swap:Disk:Display"

UPTIME_WARN_DAYS = 7
MEMORY_WARN_PERCENT = 85
DISK_WARN_FREE_PERCENT = 10
DISK_WARN_FREE_GIB = 15

# Power plans are identified by GUID (their names are translated by Windows)
POWER_SAVER = "a1841308-3541-4fab-bc81-f71556f20b4a"
POWER_BALANCED = "381b4222-f694-41f0-9685-ff5bb260df2e"
POWER_HIGH = "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c"
POWER_ULTIMATE = "e9a42b02-d5df-448d-aa00-03f14749eb61"


def _gib(value):
    return f"{value / 2**30:.1f} GiB"


# ------------------------------------------------------------------ checks (pure)

def check_uptime(seconds):
    days, rest = divmod(int(seconds), 86400)
    text = f"{days}d {rest // 3600}h" if days else f"{rest // 3600}h {rest % 3600 // 60}m"
    if days >= UPTIME_WARN_DAYS:
        return Check(WARN, "Uptime", f"{text} - use Restart (not Shut down, which keeps Fast Startup state) to clear it")
    return Check(OK, "Uptime", text)


def check_memory(total, used):
    percent = used * 100 / total
    text = f"{percent:.0f}% in use ({_gib(used)} of {_gib(total)})"
    if percent >= MEMORY_WARN_PERCENT:
        return Check(WARN, "Memory", f"{text} - close heavy programs")
    return Check(OK, "Memory", text)


def check_system_drive(drive, total, free):
    percent = free * 100 / total
    text = f"{drive} {_gib(free)} free of {_gib(total)} ({percent:.0f}%)"
    if percent < DISK_WARN_FREE_PERCENT or free < DISK_WARN_FREE_GIB * 2**30:
        return Check(WARN, "System drive", f"{text} - low free space")
    return Check(OK, "System drive", text)


def check_power_plan(guid, name):
    guid = (guid or "").lower()
    text = name or guid or "unknown"
    if guid == POWER_SAVER:
        return Check(WARN, "Power plan", f"{text} - limits CPU/GPU speed; use Balanced or High performance for games/VR")
    if guid in (POWER_HIGH, POWER_ULTIMATE):
        return Check(OK, "Power plan", text)
    return Check(INFO, "Power plan", text)


def check_pending_restart(pending):
    if pending:
        return Check(WARN, "Pending restart", "Windows is waiting for a restart to finish installing updates")
    return Check(OK, "Pending restart", "none")


def check_smart_app_control(state):
    texts = {
        "on": "ON - blocks unsigned .exe files (Pinaltune then opens through Python)",
        "evaluation": "evaluation mode - not blocking yet",
        "off": "OFF",
    }
    return Check(INFO, "Smart App Control", texts.get(state, "not detected"))


def check_gpus(gpus):
    """gpus: the fastfetch GPU list. Mentions integrated + dedicated, the usual cause of
    games / VR running on the weak GPU."""
    if not gpus:
        return Check(INFO, "Graphics", "no GPU reported by fastfetch")

    lines, kinds = [], set()
    for gpu in gpus:
        kind = (gpu.get("type") or "").strip()
        kinds.add(kind.lower())
        memory = ((gpu.get("memory") or {}).get("dedicated") or {}).get("total")
        extras = ", ".join(x for x in (kind, _gib(memory) if memory else "") if x)
        lines.append(f"{(gpu.get('name') or 'Unknown GPU').strip()}" + (f" ({extras})" if extras else ""))

    detail = "\n".join(lines)
    if "integrated" in kinds and "discrete" in kinds:
        detail += ("\nIntegrated + dedicated GPU: if a game or VR app is slow, set it to High performance in "
                   "Settings > System > Display > Graphics.")
    return Check(INFO, "Graphics", detail)


# ------------------------------------------------------------------ collectors (Windows)

_uptime_seconds = builtin_info.uptime_seconds
_memory = builtin_info.memory


def _system_drive():
    drive = os.environ.get("SystemDrive", "C:")
    usage = shutil.disk_usage(drive + "\\")
    return drive, usage.total, usage.free


def _power_plan():
    process = subprocess.run(
        ["powercfg", "/getactivescheme"], capture_output=True, text=True, errors="replace",
        timeout=15, creationflags=0x08000000 if os.name == "nt" else 0,
    )
    guid = re.search(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", process.stdout)
    name = re.search(r"\(([^)]*)\)\s*$", process.stdout.strip())
    if not guid:
        raise OSError("powercfg gave no power plan")
    return guid.group(0), name.group(1) if name else ""


def _restart_pending():
    import winreg
    keys = (
        r"SOFTWARE\Microsoft\Windows\CurrentVersion\Component Based Servicing\RebootPending",
        r"SOFTWARE\Microsoft\Windows\CurrentVersion\WindowsUpdate\Auto Update\RebootRequired",
    )
    for key in keys:
        try:
            winreg.CloseKey(winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY))
            return True
        except OSError:
            continue
    return False


def _safe_text(function):
    try:
        return function() or ""
    except Exception:
        return ""


def _safe(label, function):
    """Runs one check; a failure becomes an INFO line instead of stopping the diagnostics."""
    try:
        return function()
    except Exception as e:
        return Check(INFO, label, f"could not check ({e})")


BASIC_CHECKS = (
    ("Uptime", lambda: check_uptime(_uptime_seconds())),
    ("Memory", lambda: check_memory(*_memory())),
    ("System drive", lambda: check_system_drive(*_system_drive())),
    ("Pending restart", lambda: check_pending_restart(_restart_pending())),
    ("Power plan", lambda: check_power_plan(*_power_plan())),
    ("Smart App Control", lambda: check_smart_app_control(integration.sac_state())),
)


# ------------------------------------------------------------------ report

def build_report(version, system_text, checks, fastfetch_error="", builtin=False):
    """The text that goes to the clipboard."""
    lines = [
        "=== Pinaltune Machine Diagnostics ===",
        f"Pinaltune v{version}  |  {datetime.now():%Y-%m-%d %H:%M}",
        "",
        "--- System (built-in, fastfetch unavailable) ---" if builtin else "--- System (fastfetch) ---",
    ]
    if system_text.strip():
        lines.append(system_text.strip())
    else:
        lines.append(f"(fastfetch unavailable: {fastfetch_error or 'no output'})")
    lines += ["", "--- Diagnostics ---"]
    for check in checks:
        first, *rest = check.detail.split("\n")
        lines.append(f"[{check.status}] {check.label}: {first}")
        lines += [f"       {line}" for line in rest]
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------ run

def run(log, on_check, install=None):
    """Runs everything. log(text) reports progress, on_check(Check) is called as each check
    finishes. fastfetch runs in the background while the other checks run.
    If fastfetch cannot be installed or started (unsigned .exe blocked by Smart App Control or
    an antivirus, no internet...), the built-in reader (builtin_info) takes over, so the report
    is still complete; "fastfetch_error" then says why and "builtin" is True.
    Returns {"system_text", "checks", "fastfetch_error", "builtin"}."""
    ensure = install or fastfetch_tool.ensure
    result = {"system_text": "", "checks": [], "fastfetch_error": "", "builtin": False}

    path = None
    try:
        path = ensure(log)
    except fastfetch_tool.FastfetchError as e:
        result["fastfetch_error"] = str(e)

    jobs = {}
    pool = ThreadPoolExecutor(max_workers=2)
    try:
        if path:
            log("Reading the hardware with fastfetch in the background...")
            jobs["text"] = pool.submit(fastfetch_tool.run, path, ["--logo", "none", "--structure", TEXT_MODULES])
            jobs["json"] = pool.submit(fastfetch_tool.get_json, path, "GPU")

        for label, function in BASIC_CHECKS:
            check = _safe(label, function)
            result["checks"].append(check)
            on_check(check)

        gpus = None
        if path:
            try:
                result["system_text"] = jobs["text"].result(timeout=90)
            except Exception as e:
                result["fastfetch_error"] = str(e)
            try:
                found = jobs["json"].result(timeout=90).get("GPU") or []
                gpus = found if isinstance(found, list) else []
            except Exception as e:
                result["fastfetch_error"] = result["fastfetch_error"] or str(e)

        if not result["system_text"].strip():
            log("fastfetch is not available - using the built-in reader instead...")
            result["system_text"] = _safe_text(builtin_info.info_text)
            result["builtin"] = bool(result["system_text"].strip())
        if gpus is None:
            try:
                gpus = builtin_info.gpus()
            except Exception:
                gpus = []
        check = check_gpus(gpus)
        result["checks"].append(check)
        on_check(check)
    finally:
        pool.shutdown(wait=False)
    return result

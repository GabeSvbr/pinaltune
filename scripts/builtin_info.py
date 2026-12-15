"""
Built-in machine info - works WITHOUT fastfetch.exe.

fastfetch.exe is an unsigned program, so Windows Smart App Control or an antivirus may
refuse to run it (or delete it). When that happens, Pinaltune falls back to this module,
which only reads the registry and Windows APIs through Python. Every field is optional:
whatever cannot be read is simply left out, nothing here raises.

The GPU list has the same shape as fastfetch's JSON, so the diagnostics can use either.
"""

import ctypes
import os
import platform
import shutil
import string

try:
    import winreg
except ImportError:  # not on Windows
    winreg = None

_GIB = 2**30
_PLACEHOLDERS = {
    "", "system product name", "system manufacturer", "system version", "to be filled by o.e.m.",
    "default string", "not specified", "none", "o.e.m.", "type1productconfigid",
}
_VIRTUAL_ADAPTERS = ("remote display", "virtual", "basic render", "mirage", "indirect display", "parsec")
_DISPLAY_CLASS = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"


def _gib(value):
    return f"{value / _GIB:.1f} GiB"


# ------------------------------------------------------------------ registry helpers

def _read(path, name, default=""):
    if winreg is None:
        return default
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as key:
            return winreg.QueryValueEx(key, name)[0]
    except OSError:
        return default


def _clean(value):
    """Registry text without placeholders ('To be filled by O.E.M.') and extra spaces."""
    text = " ".join(str(value).split())
    return "" if text.lower() in _PLACEHOLDERS else text


def _join(*parts):
    return " ".join(p for p in (_clean(x) for x in parts) if p)


# ------------------------------------------------------------------ pieces of information

def os_line():
    base = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion"
    product = _clean(_read(base, "ProductName")) or platform.system()
    build = str(_read(base, "CurrentBuildNumber") or _read(base, "CurrentBuild"))
    if build.isdigit() and int(build) >= 22000:  # Windows 11 still says "Windows 10" in ProductName
        product = product.replace("Windows 10", "Windows 11")
    version = _clean(_read(base, "DisplayVersion") or _read(base, "ReleaseId"))
    ubr = _read(base, "UBR", "")
    detail = f"(build {build}" + (f".{ubr}" if ubr != "" else "") + ")" if build else ""
    return _join(product, version, detail, platform.machine())


def host_line():
    bios = r"HARDWARE\DESCRIPTION\System\BIOS"
    return _join(_read(bios, "SystemManufacturer"), _read(bios, "SystemProductName"))


def board_line():
    bios = r"HARDWARE\DESCRIPTION\System\BIOS"
    return _join(_read(bios, "BaseBoardManufacturer"), _read(bios, "BaseBoardProduct"))


def bios_line():
    bios = r"HARDWARE\DESCRIPTION\System\BIOS"
    return _join(_read(bios, "BIOSVendor"), _read(bios, "BIOSVersion"), _read(bios, "BIOSReleaseDate"))


def cpu_line():
    name = _clean(_read(r"HARDWARE\DESCRIPTION\System\CentralProcessor\0", "ProcessorNameString"))
    if not name:
        return ""
    threads = os.cpu_count()
    return f"{name} ({threads} threads)" if threads else name


def uptime_seconds():
    kernel32 = ctypes.windll.kernel32
    kernel32.GetTickCount64.restype = ctypes.c_ulonglong
    return kernel32.GetTickCount64() / 1000


def memory():
    """(total, used) physical memory in bytes."""
    class MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [
            ("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
            ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
        ]
    status = MEMORYSTATUSEX()
    status.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        raise OSError("GlobalMemoryStatusEx failed")
    return status.ullTotalPhys, status.ullTotalPhys - status.ullAvailPhys


def _gpu_type(name):
    """Best guess from the name only: 'Integrated', 'Discrete' or '' (unknown)."""
    lowered = name.lower()
    if any(k in lowered for k in ("uhd graphics", "iris", "hd graphics", "radeon(tm) graphics", "radeon graphics", "vega")):
        return "Integrated"
    if any(k in lowered for k in ("geforce", "rtx", "gtx", "quadro", "nvidia", "arc ", "radeon rx", "radeon pro")):
        return "Discrete"
    return ""


def _video_memory(key):
    """Dedicated video memory in bytes, from the driver's registry entry (0 if unknown)."""
    for name in ("HardwareInformation.qwMemorySize", "HardwareInformation.MemorySize"):
        try:
            value = winreg.QueryValueEx(key, name)[0]
        except OSError:
            continue
        if isinstance(value, (bytes, bytearray)):
            value = int.from_bytes(value[:8], "little")
        if isinstance(value, int) and value > 0:
            return value
    return 0


def gpus():
    """Video adapters, in the same shape as fastfetch's JSON GPU entries."""
    found, seen = [], set()
    if winreg is None:
        return found
    try:
        root = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _DISPLAY_CLASS, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY)
    except OSError:
        return found
    with root:
        index = 0
        while True:
            try:
                sub = winreg.EnumKey(root, index)
            except OSError:
                break
            index += 1
            if not sub.isdigit():  # skips "Configuration", "Properties"
                continue
            try:
                with winreg.OpenKey(root, sub) as key:
                    name = _clean(winreg.QueryValueEx(key, "DriverDesc")[0])
                    memory_bytes = _video_memory(key)
            except OSError:
                continue
            if not name or any(v in name.lower() for v in _VIRTUAL_ADAPTERS) or (name, memory_bytes) in seen:
                continue
            seen.add((name, memory_bytes))
            found.append({
                "name": name,
                "type": _gpu_type(name),
                "memory": {"dedicated": {"total": memory_bytes or None}},
            })
    return found


def disks():
    """[(letter, used, total)] for the fixed (internal) drives."""
    result = []
    kernel32 = ctypes.windll.kernel32
    mask = kernel32.GetLogicalDrives()
    for number, letter in enumerate(string.ascii_uppercase):
        if not mask & (1 << number):
            continue
        root = f"{letter}:\\"
        if kernel32.GetDriveTypeW(root) != 3:  # DRIVE_FIXED
            continue
        try:
            usage = shutil.disk_usage(root)
        except OSError:
            continue
        result.append((letter, usage.used, usage.total))
    return result


class DEVMODEW(ctypes.Structure):
    """Windows DEVMODEW (220 bytes). Only fixed-size integers (the two name fields are 32 x 16-bit
    units, not c_wchar) so the layout is exactly the Windows one on any system."""
    _fields_ = [
        ("dmDeviceName", ctypes.c_uint16 * 32), ("dmSpecVersion", ctypes.c_uint16),
        ("dmDriverVersion", ctypes.c_uint16), ("dmSize", ctypes.c_uint16), ("dmDriverExtra", ctypes.c_uint16),
        ("dmFields", ctypes.c_uint32),
        ("dmPositionX", ctypes.c_int32), ("dmPositionY", ctypes.c_int32),
        ("dmDisplayOrientation", ctypes.c_uint32), ("dmDisplayFixedOutput", ctypes.c_uint32),
        ("dmColor", ctypes.c_int16), ("dmDuplex", ctypes.c_int16), ("dmYResolution", ctypes.c_int16),
        ("dmTTOption", ctypes.c_int16), ("dmCollate", ctypes.c_int16),
        ("dmFormName", ctypes.c_uint16 * 32), ("dmLogPixels", ctypes.c_uint16),
        ("dmBitsPerPel", ctypes.c_uint32), ("dmPelsWidth", ctypes.c_uint32), ("dmPelsHeight", ctypes.c_uint32),
        ("dmDisplayFlags", ctypes.c_uint32), ("dmDisplayFrequency", ctypes.c_uint32),
        ("dmICMMethod", ctypes.c_uint32), ("dmICMIntent", ctypes.c_uint32),
        ("dmMediaType", ctypes.c_uint32), ("dmDitherType", ctypes.c_uint32),
        ("dmReserved1", ctypes.c_uint32), ("dmReserved2", ctypes.c_uint32),
        ("dmPanningWidth", ctypes.c_uint32), ("dmPanningHeight", ctypes.c_uint32),
    ]


def display_line():
    """Resolution and refresh rate of the main screen (the real one, not the DPI-scaled one)."""
    mode = DEVMODEW()
    mode.dmSize = ctypes.sizeof(DEVMODEW)
    if not ctypes.windll.user32.EnumDisplaySettingsW(None, -1, ctypes.byref(mode)):  # ENUM_CURRENT_SETTINGS
        return ""
    text = f"{mode.dmPelsWidth}x{mode.dmPelsHeight}"
    if mode.dmDisplayFrequency > 1:
        text += f" @ {mode.dmDisplayFrequency} Hz"
    monitors = ctypes.windll.user32.GetSystemMetrics(80)  # SM_CMONITORS
    return text + (f" ({monitors} monitors)" if monitors > 1 else "")


def _uptime_text(seconds):
    days, rest = divmod(int(seconds), 86400)
    hours, minutes = rest // 3600, rest % 3600 // 60
    parts = ([f"{days} day{'s' if days != 1 else ''}"] if days else []) + \
            ([f"{hours} hour{'s' if hours != 1 else ''}"] if hours else []) + [f"{minutes} min{'s' if minutes != 1 else ''}"]
    return ", ".join(parts)


def _safe(function):
    try:
        return function()
    except Exception:
        return None


def info_text():
    """fastfetch-style text ('Label: value' lines) built only from Windows data."""
    lines = []

    def add(label, value):
        if value:
            lines.append(f"{label}: {value}")

    add("OS", _safe(os_line))
    add("Host", _safe(host_line))
    add("Board", _safe(board_line))
    add("BIOS", _safe(bios_line))
    seconds = _safe(uptime_seconds)
    add("Uptime", _uptime_text(seconds) if seconds is not None else "")
    add("CPU", _safe(cpu_line))
    for gpu in _safe(gpus) or []:
        total = gpu["memory"]["dedicated"]["total"]
        add("GPU", gpu["name"] + (f" ({_gib(total)})" if total else ""))
    ram = _safe(memory)
    if ram:
        total, used = ram
        add("Memory", f"{_gib(used)} / {_gib(total)} ({used * 100 / total:.0f}%)")
    for letter, used, total in _safe(disks) or []:
        add(f"Disk ({letter}:)", f"{_gib(used)} / {_gib(total)} ({used * 100 / total:.0f}%)")
    add("Display", _safe(display_line))
    return "\n".join(lines) + ("\n" if lines else "")

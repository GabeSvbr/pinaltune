"""
Fortnite Save the World - daily V-Bucks mission notifications.

Reads https://freethevbucks.com/timed-missions/ (no login needed, same parser as
stw_vbucks_site.py) and shows a Windows notification once per day, sent by "Pinaltune"
with the Eva tray icon as its image:

    Save the World Vbucks Missions
    Daily Quests:
    (124) - Twine Peaks          <- (mission power level) - zone
    (64) - Canny Valley

    or, when there are none:  No daily quests with V-Bucks today

The STW day resets at 00:00 UTC (21:00 in Brasilia). The check runs inside the tray
helper (PinaltuneTray), so the tray icon must be running; the console app only
switches the feature ON/OFF and offers tests.

Settings live in %APPDATA%\\Pinaltune\\stw.json (shared by the tray and the console app).
"""

import hashlib
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import PureWindowsPath
from xml.sax.saxutils import escape, quoteattr

try:
    import winreg
except ImportError:  # not on Windows
    winreg = None

import integration

_BASE_DIR = getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

URL = "https://freethevbucks.com/timed-missions/"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; pinaltune-stw/1.0)",
    "Accept-Language": "en-US,en;q=0.9",
}
ZONES = {"stonewood", "plankerton", "canny valley", "twine peaks"}
REGEX_VBUCKS = re.compile(r"V-Bucks\s*\(x(\d+)\)", re.IGNORECASE)

APP_NAME = "Pinaltune"                        # name Windows shows as the sender
TOAST_AUMID = "Pinaltune"                     # sender id of the toast (registered by register_identity)
OTHER_AUMIDS = ("Pinaltune.Manager",)         # id set by main.py: also gets the "Pinaltune" name
TITLE = "Save the World Vbucks Missions"
HEADER = "Daily Quests:"
NO_VBUCKS_TEXT = "No daily quests with V-Bucks today"

SETTINGS_FILE = os.path.join(integration.CONFIG_DIR, "stw.json")
NOTIFY_ICON = os.path.join(integration.CONFIG_DIR, "notify_icon.png")  # made from Eva_Icon_Tray.ico

POLL_SECONDS = 30                       # how often the tray looks at the clock / the setting
ERROR_RETRY = timedelta(minutes=10)     # site/network failure
STALE_RETRY = timedelta(minutes=5)      # site still shows yesterday's missions
STALE_WINDOW = timedelta(hours=2)       # how long after the reset we wait for the site to update

_DEFAULTS = {
    "enabled": False,    # STW Notifications ON/OFF
    "last_day": "",      # UTC day (YYYY-MM-DD) that already got its notification
    "signature": "",     # fingerprint of the missions of that notification (detects a stale page)
    "last_check": "",    # last time the site was read (UTC, ISO)
    "last_error": "",    # last failure, empty when the last check worked
}


# ------------------------------------------------------------------ settings

def load_settings():
    data = dict(_DEFAULTS)
    try:
        with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
            loaded = json.load(f)
        if isinstance(loaded, dict):
            for key in _DEFAULTS:
                if key in loaded:
                    data[key] = loaded[key]
    except (OSError, ValueError):
        pass
    data["enabled"] = bool(data["enabled"])
    return data


def save_settings(**changes):
    """Merges the changes into stw.json (atomic write: the tray and the console app both use it)."""
    data = load_settings()
    data.update(changes)
    os.makedirs(integration.CONFIG_DIR, exist_ok=True)
    tmp = f"{SETTINGS_FILE}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.replace(tmp, SETTINGS_FILE)
    return data


def is_enabled():
    return load_settings()["enabled"]


def set_enabled(value):
    return save_settings(enabled=bool(value))["enabled"]


def force_recheck():
    """Makes the tray treat today as 'not notified yet' (used by the tests)."""
    save_settings(last_day="", signature="")


# ------------------------------------------------------------------ site reading

def extract_missions(soup):
    """
    Walks the page in the order it appears:
      - a zone title (STONEWOOD, PLANKERTON...) changes the current zone;
      - an image with title "Type - Biome" starts a new mission;
      - the following texts (power level + rewards) belong to that mission.
    Stops at the first <h1>, where the explanatory text of the site begins.
    """
    from bs4 import NavigableString, Tag

    missions = []
    zone = "Unknown"
    current = None

    def close():
        nonlocal current
        if current:
            text = " ".join(current["texts"])
            match = REGEX_VBUCKS.search(text)
            current["vbucks"] = int(match.group(1)) if match else 0
            numbers = [t for t in current["texts"] if t.isdigit()]
            current["power"] = numbers[0] if numbers else "?"
            rest = [t for t in current["texts"] if t != current["power"]]
            current["rewards"] = " ".join(rest).replace(" ,", ",")
            missions.append(current)
            current = None

    if soup.body is None:
        return missions

    for node in soup.body.descendants:
        if isinstance(node, Tag):
            if node.name == "h1":
                break
            title = node.get("title") if node.name == "img" else None
            if title and " - " in title:
                close()
                kind, biome = title.split(" - ", 1)
                current = {"zone": zone, "type": kind.strip(), "biome": biome.strip(), "texts": []}
        elif isinstance(node, NavigableString):
            text = str(node).strip()
            if not text:
                continue
            if text.lower() in ZONES:
                close()
                zone = text.title()
            elif current is not None:
                current["texts"].append(text)

    close()
    return missions


def fetch_missions():
    """Downloads and parses the page. Raises on network errors or if no mission is found."""
    import requests
    from bs4 import BeautifulSoup

    response = requests.get(URL, headers=HEADERS, timeout=30)
    response.raise_for_status()
    missions = extract_missions(BeautifulSoup(response.text, "html.parser"))
    if not missions:
        raise RuntimeError("no missions found on the page (the site layout may have changed)")
    return missions


def vbucks_missions(missions):
    return [m for m in missions if m["vbucks"] > 0]


def signature(missions):
    raw = json.dumps([[m["zone"], m["type"], m["biome"], m["power"], m["rewards"]] for m in missions])
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def build_notification(missions):
    """(title, text) of the notification. One line per V-Bucks mission,
    '(power level) - zone', highest level first."""
    found = vbucks_missions(missions)
    if not found:
        return TITLE, NO_VBUCKS_TEXT

    def level(m):
        return int(m["power"]) if m["power"].isdigit() else -1

    lines = [f"({m['power']}) - {m['zone']}" for m in sorted(found, key=level, reverse=True)]
    return TITLE, HEADER + "\n" + "\n".join(lines)


# ------------------------------------------------------------------ notification

def tray_image():
    """The tray icon image (icons/Eva_Icon_Tray.ico), for the pystray fallback."""
    from PIL import Image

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
        return Image.new("RGBA", (64, 64), (124, 77, 255, 255))


def prepare_icon():
    """Makes a PNG (largest size) from Eva_Icon_Tray.ico in %APPDATA%\\Pinaltune. The
    notification needs a stable file path; the packaged tray unpacks to a temp folder that
    disappears. Returns the PNG path, or None if it could not be made."""
    from PIL import Image

    source = os.path.join(_BASE_DIR, "icons", "Eva_Icon_Tray.ico")
    try:
        img = Image.open(source)
        sizes = img.info.get("sizes") or {img.size}
        biggest = max(sizes)
        img.size = biggest
        img.load()
        os.makedirs(integration.CONFIG_DIR, exist_ok=True)
        img.convert("RGBA").save(NOTIFY_ICON, "PNG")
        return NOTIFY_ICON
    except Exception:
        return NOTIFY_ICON if os.path.isfile(NOTIFY_ICON) else None


def register_identity(icon_path=None):
    """Tells Windows that notifications from Pinaltune are called "Pinaltune" (instead of the
    raw id, e.g. "Pinaltune.Manager") and gives them the Eva icon. Per user, no admin needed."""
    if winreg is None:
        return
    for aumid in (TOAST_AUMID, *OTHER_AUMIDS):
        try:
            with winreg.CreateKeyEx(
                winreg.HKEY_CURRENT_USER, rf"Software\Classes\AppUserModelId\{aumid}", 0, winreg.KEY_SET_VALUE
            ) as key:
                winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, APP_NAME)
                if icon_path:
                    winreg.SetValueEx(key, "IconUri", 0, winreg.REG_SZ, icon_path)
        except OSError:
            pass


def _toast_xml(title, text, image):
    """Toast layout: Eva icon as the image, bold title, then the lines of the list."""
    lines = text.split("\n")
    body = "\n".join(lines[:3])
    rest = "\n".join(lines[3:])
    xml = '<toast><visual><binding template="ToastGeneric">'
    if image:
        try:
            uri = PureWindowsPath(image).as_uri()  # file:///C:/... with spaces/accents encoded
        except ValueError:
            uri = image
        xml += f'<image placement="appLogoOverride" src={quoteattr(uri)}/>'
    xml += f"<text>{escape(title)}</text><text>{escape(body)}</text>"
    if rest:
        xml += f"<text>{escape(rest)}</text>"
    return xml + "</binding></visual></toast>"


_PS_TOAST = (
    "$ErrorActionPreference = 'Stop'; "
    "[void][Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]; "
    "[void][Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime]; "
    "$doc = New-Object Windows.Data.Xml.Dom.XmlDocument; "
    "$doc.LoadXml($env:PINALTUNE_TOAST_XML); "
    "$toast = New-Object Windows.UI.Notifications.ToastNotification $doc; "
    "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($env:PINALTUNE_TOAST_AUMID).Show($toast)"
)


def send_toast(title, text):
    """Shows a native Windows notification (sender "Pinaltune", Eva icon as the image).
    The text goes to PowerShell through environment variables, so nothing needs quoting.
    Raises if Windows refuses it."""
    icon = prepare_icon()
    register_identity(icon)

    env = os.environ.copy()
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:  # the packaged exe puts its temp folder first in PATH; keep it out of PowerShell
        bad = os.path.normcase(os.path.normpath(meipass))
        env["PATH"] = os.pathsep.join(
            p for p in env.get("PATH", "").split(os.pathsep)
            if os.path.normcase(os.path.normpath(p)) != bad
        )
    env["PINALTUNE_TOAST_XML"] = _toast_xml(title, text, icon)
    env["PINALTUNE_TOAST_AUMID"] = TOAST_AUMID

    result = subprocess.run(
        [integration.powershell_exe(), "-NoProfile", "-NonInteractive", "-Command", _PS_TOAST],
        env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=30, creationflags=0x08000000,  # CREATE_NO_WINDOW
    )
    if result.returncode != 0:
        raise RuntimeError((result.stderr or result.stdout).strip() or f"PowerShell exit code {result.returncode}")


def notify(title, text, fallback=None):
    """Sends the notification as a Windows toast. If that fails and a fallback was given
    (the tray's own balloon), uses it. Returns 'toast' or 'balloon'."""
    try:
        send_toast(title, text)
        return "toast"
    except Exception:
        if fallback is None:
            raise
        fallback(title, text)
        return "balloon"


def _balloon(title, text, seconds=7):
    """Fallback for the console app: a plain balloon through a temporary tray icon."""
    import pystray

    icon = pystray.Icon("PinaltuneSTWTest", tray_image(), APP_NAME)

    def setup(i):
        try:
            i.visible = True
            time.sleep(1.0)           # let Windows register the icon first
            i.notify(text, title)
            time.sleep(seconds)
        finally:
            i.stop()

    icon.run(setup=setup)


def show_notification(title, text):
    """For the tests in the console app. Returns 'toast' or 'balloon'."""
    return notify(title, text, fallback=_balloon)


# ------------------------------------------------------------------ daily check (tray)

def _utcnow():
    return datetime.now(timezone.utc)


def check_once(notify, retry_at=None):
    """One step of the daily check. Returns when to try again (datetime) or None.
    notify(title, text) shows the notification."""
    settings = load_settings()
    if not settings["enabled"]:
        return None

    now = _utcnow()
    today = now.date().isoformat()
    if settings["last_day"] == today:
        return None
    if retry_at is not None and now < retry_at:
        return retry_at

    try:
        missions = fetch_missions()
    except Exception as e:
        save_settings(last_check=now.isoformat(), last_error=str(e))
        return now + ERROR_RETRY

    sig = signature(missions)
    since_reset = now - now.replace(hour=0, minute=0, second=0, microsecond=0)
    if sig == settings["signature"] and since_reset < STALE_WINDOW:
        # Same missions as the last notification right after the reset: the site has
        # not updated yet, so wait instead of announcing yesterday's missions.
        save_settings(last_check=now.isoformat(), last_error="")
        return now + STALE_RETRY

    title, text = build_notification(missions)
    try:
        notify(title, text)
    except Exception as e:
        save_settings(last_check=now.isoformat(), last_error=f"notification failed: {e}")
        return now + ERROR_RETRY

    save_settings(last_day=today, signature=sig, last_check=now.isoformat(), last_error="")
    return None


def daily_loop(notify, stop_event):
    """Runs in a background thread of the tray helper. Looks every POLL_SECONDS; the
    setting is re-read each time, so turning it ON/OFF in the console takes effect fast.
    It also covers a PC that was off/asleep at the reset: the first check after the
    tray starts notifies the day that has not been announced yet."""
    retry_at = None
    while not stop_event.is_set():
        try:
            retry_at = check_once(notify, retry_at)
        except Exception:
            retry_at = _utcnow() + ERROR_RETRY
        stop_event.wait(POLL_SECONDS)


def next_reset_local():
    """Next 00:00 UTC, as a local-time datetime (for the status screen)."""
    now = _utcnow()
    nxt = now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
    return nxt.astimezone()

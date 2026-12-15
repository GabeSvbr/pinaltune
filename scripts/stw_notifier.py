"""
Fortnite Save the World - daily V-Bucks mission notifications.

Reads https://freethevbucks.com/timed-missions/ (no login needed, same parser as
stw_vbucks_site.py) and shows a notification once per day, as Pinaltune's own popup
(scripts/popup.py: dark window, theme-colored stripe, Eva icon - not the Windows toast):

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
import sys
from datetime import datetime, timedelta, timezone

try:
    import winreg
except ImportError:  # not on Windows
    winreg = None

try:
    import winsound
except ImportError:  # not on Windows
    winsound = None

import audio
import integration
import popup

_BASE_DIR = getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

URL = "https://freethevbucks.com/timed-missions/"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; pinaltune-stw/1.0)",
    "Accept-Language": "en-US,en;q=0.9",
}
ZONES = {"stonewood", "plankerton", "canny valley", "twine peaks"}
REGEX_VBUCKS = re.compile(r"V-Bucks\s*\(x(\d+)\)", re.IGNORECASE)

# Registry keys / icon file that versions up to 2.6.5 created for the Windows toast
# (removed by cleanup_legacy_toast(), which the tray runs at startup).
_LEGACY_AUMIDS = ("Pinaltune", "Pinaltune.Manager")
TITLE = "Save the World Vbucks Missions"
HEADER = "Daily Quests:"
NO_VBUCKS_TEXT = "No daily quests with V-Bucks today"

SETTINGS_FILE = os.path.join(integration.CONFIG_DIR, "stw.json")
_LEGACY_NOTIFY_ICON = os.path.join(integration.CONFIG_DIR, "notify_icon.png")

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
    "sound": True,       # play STW_Notification_Sound.wav with each notification
    "volume": 70,        # notification volume, 0-100 (independent of the menu volume)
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
    data["sound"] = bool(data["sound"])
    try:
        data["volume"] = max(0, min(100, int(data["volume"])))
    except (TypeError, ValueError):
        data["volume"] = _DEFAULTS["volume"]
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


def is_sound_enabled():
    return load_settings()["sound"]


def set_sound_enabled(value):
    return save_settings(sound=bool(value))["sound"]


def get_volume():
    return load_settings()["volume"]


def set_volume(percent):
    """Saves the notification volume (clamped to 0-100) and returns it."""
    return save_settings(volume=max(0, min(100, int(percent))))["volume"]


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


# ------------------------------------------------------------------ sound

SOUND_FILE = os.path.join(_BASE_DIR, "Sounds", "STW_Notification_Sound.wav")


def _play(percent):
    """Plays the sound through the pygame mixer (audio.py) at percent/100 volume. A new call
    replaces the one still playing, so changing the volume while it plays restarts it at once."""
    if os.path.isfile(SOUND_FILE):
        audio.play_notification(SOUND_FILE, percent / 100)


def play_sound(force=False):
    """Plays the notification sound at the saved volume, interrupting any sound that is
    still playing. Does nothing while 'Notification Sounds' is OFF, unless force=True."""
    settings = load_settings()
    if settings["sound"] or force:
        _play(settings["volume"])


def play_sound_preview():
    """Plays the sound once so the volume can be heard (used by the volume option)."""
    play_sound(force=True)


# ------------------------------------------------------------------ notification

def notify(title, text):
    """Shows the notification as Pinaltune's own popup (scripts/popup.py) and plays the
    notification sound. No fallback: if the popup cannot be shown this raises, and the
    daily check records the error in stw.json and tries again later."""
    popup.show(title, text)
    play_sound()


def show_notification(title, text):
    """For the tests in the console app."""
    notify(title, text)


def cleanup_legacy_toast():
    """Removes what the old Windows-toast notification left behind: the registry keys
    HKCU\\Software\\Classes\\AppUserModelId\\Pinaltune(.Manager) and notify_icon.png.
    Safe to run on every start: it does nothing when they are already gone."""
    if winreg is not None:
        for aumid in _LEGACY_AUMIDS:
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, rf"Software\Classes\AppUserModelId\{aumid}")
            except OSError:
                pass
    try:
        os.remove(_LEGACY_NOTIFY_ICON)
    except OSError:
        pass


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

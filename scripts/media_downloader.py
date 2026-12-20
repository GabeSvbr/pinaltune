"""
Download Web Media: downloads video, audio, images and galleries from almost any site.

Tries yt-dlp first (videos / audio) and, when that fails, gallery-dl (images, galleries,
Instagram, Reddit, Twitter/X, Pinterest, ...). One link at a time, as video or audio only. Files go straight into the output folder.

Opened from  Features >> Download Web Media  and from the tray's "Download Web Media".
"""

import importlib
import importlib.util
import msvcrt
import os
import re
import shutil
import subprocess
import sys
import threading
import time

import audio
import termutil
import theme

_BASE_DIR = getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SOUNDS_DIR = os.path.join(_BASE_DIR, "Sounds")
DOWNLOADS_DIR = os.path.join(os.path.expanduser("~"), "Downloads", "output")

_RESET = "\033[0m"
_GREEN = "\033[1;92m"
_YELLOW = "\033[1;33m"
_RED = "\033[31m"
_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")



# =========================
# SMALL HELPERS
# =========================

def clear_console():
    termutil.clear()


def bar():
    print(theme.bar_line())


def _play_sound_safe(path):
    """Plays a short UI sound if the file exists; fails silently otherwise."""
    if not os.path.exists(path):
        return
    try:
        audio.play(path)
    except Exception:
        pass


def confirmation():
    input(f"     {_GREEN}continue...{_RESET}")
    _play_sound_safe(os.path.join(SOUNDS_DIR, "menu_back.wav"))


def play_completion():
    _play_sound_safe(os.path.join(SOUNDS_DIR, "completion.wav"))


def _short_error(error, limit=200):
    """One-line, color-free version of an exception message."""
    text = _ANSI.sub("", str(error)).strip().replace("\n", " ")
    return text[:limit] + ("..." if len(text) > limit else "")


def _new_settings():
    return {"audio": False, "cookies": None, "cookie_file": None, "tool": "auto"}


# =========================
# PACKAGES (yt-dlp + gallery-dl) AND FFMPEG
# =========================

_PACKAGES = (("yt_dlp", "yt-dlp"), ("gallery_dl", "gallery-dl"))


def _preload():
    """Importing yt-dlp is slow: do it in the background while the links are being pasted."""
    for module, _pip in _PACKAGES:
        try:
            importlib.import_module(module)
        except Exception:
            pass  # the download imports it again and shows the error


def _ensure_packages():
    """Makes sure yt-dlp and gallery-dl are available (pip install when they are not)."""
    missing = [pip for module, pip in _PACKAGES if importlib.util.find_spec(module) is None]
    if not missing:
        threading.Thread(target=_preload, daemon=True).start()
        return True

    if getattr(sys, "frozen", False):
        print(f"{_RED}[error] {', '.join(missing)} is missing from this build. Re-run build_exe.bat.{_RESET}")
        confirmation()
        return False

    print(f"{theme.ansi()}>>  {', '.join(missing)} not found, installing...{_RESET}")
    try:
        subprocess.run([sys.executable, "-m", "pip", "install", "-U", *missing], check=True)
        importlib.invalidate_caches()
        for module, _pip in _PACKAGES:
            importlib.import_module(module)
        return True
    except Exception as e:
        print(f"{_RED}[error] could not install {', '.join(missing)}: {e}{_RESET}")
        confirmation()
        return False


def _ffmpeg_location():
    """Folder with ffmpeg.exe: the PATH first, then the copy that ani-cli / build_exe.bat install
    (%LOCALAPPDATA%\\ffmpeg_custom). None when ffmpeg is not installed."""
    found = shutil.which("ffmpeg")
    if found:
        return os.path.dirname(found)
    base = os.path.join(os.environ.get("LOCALAPPDATA", ""), "ffmpeg_custom")
    for folder, _dirs, files in os.walk(base):
        if "ffmpeg.exe" in files:
            return folder
    return None


# =========================
# DOWNLOADING
# =========================

def _progress_hook(d):
    if d.get("status") == "downloading":
        pct = _ANSI.sub("", d.get("_percent_str", "")).strip()
        speed = _ANSI.sub("", d.get("_speed_str", "")).strip()
        eta = _ANSI.sub("", d.get("_eta_str", "")).strip()
        print(f"\r{theme.ansi()}   {pct}  {speed}  ETA {eta}   {_RESET}", end="", flush=True)
    elif d.get("status") == "finished":
        print(f"\n   {_GREEN}[ok]{_RESET} file downloaded, processing...")


def _cookie_options(settings):
    """(browser, cookies.txt path) chosen in the options; at most one is set."""
    choice = settings["cookies"]
    if choice == "file":
        return None, settings["cookie_file"]
    return choice, None


def download_with_ytdlp(url, settings, ffmpeg):
    from yt_dlp import YoutubeDL

    options = {
        "outtmpl": os.path.join(DOWNLOADS_DIR, "%(title).80s.%(ext)s"),
        "progress_hooks": [_progress_hook],
        "noplaylist": True,  # one video per link
        "retries": 5,
        "sleep_interval": 1,  # short pause between downloads
        "quiet": True,
        "no_warnings": True,
    }
    if ffmpeg:
        options["ffmpeg_location"] = ffmpeg

    if settings["audio"]:
        if ffmpeg:
            options["format"] = "bestaudio/best"
            options["postprocessors"] = [{
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "192",
            }]
        else:
            # No ffmpeg: converting to MP3 is impossible, so keep the audio as downloaded
            options["format"] = "bestaudio[ext=m4a]/bestaudio/best"
            print(f"   {_YELLOW}[note] ffmpeg is not installed: the audio is saved as M4A/WEBM, not MP3.{_RESET}")
    elif ffmpeg:
        options["format"] = "bestvideo*+bestaudio/best"
        options["merge_output_format"] = "mp4"
    else:
        # No ffmpeg: video and audio cannot be merged, so take the best single-file MP4
        options["format"] = "best[ext=mp4]/best"
        print(f"   {_YELLOW}[note] ffmpeg is not installed: video limited to the best single-file quality (usually 720p).{_RESET}")

    browser, cookie_file = _cookie_options(settings)
    if browser:
        options["cookiesfrombrowser"] = (browser,)
    elif cookie_file:
        options["cookiefile"] = cookie_file

    with YoutubeDL(options) as ydl:
        ydl.download([url])


def download_with_gallerydl(url, settings):
    from gallery_dl import config, job

    config.clear()
    config.load()  # loads the user's gallery-dl.conf, if there is one
    # straight into the output folder: no <site>/<user>/... subfolders
    config.set((), "base-directory", DOWNLOADS_DIR)
    config.set(("extractor",), "directory", [])

    browser, cookie_file = _cookie_options(settings)
    if browser:
        config.set(("extractor",), "cookies", [browser])
    elif cookie_file:
        config.set(("extractor",), "cookies", cookie_file)

    status = job.DownloadJob(url).run()
    if status != 0:
        raise RuntimeError(f"gallery-dl finished with code {status}")


def process_url(url, settings, ffmpeg):
    """Downloads one link. Returns True when one of the tools managed to do it."""
    print()
    print(f"{theme.accent('===')} {theme.color(url)}")

    if settings["tool"] == "yt-dlp":
        order = ["yt-dlp"]
    elif settings["tool"] == "gallery-dl":
        order = ["gallery-dl"]
    else:
        order = ["yt-dlp", "gallery-dl"]

    for tool in order:
        try:
            print(f"{theme.ansi()}>>  trying {tool}...{_RESET}")
            if tool == "yt-dlp":
                download_with_ytdlp(url, settings, ffmpeg)
            else:
                download_with_gallerydl(url, settings)
            print(f"{_GREEN}[ok]{_RESET} downloaded with {tool}")
            return True
        except KeyboardInterrupt:
            raise
        except Exception as e:
            print(f"\n   {_YELLOW}{tool} failed:{_RESET} {_short_error(e)}")

    print(f"{_RED}[error] could not download this link with any of the tools.{_RESET}")
    return False


def run_download(url, settings):
    """Downloads ONE link and prints the result. Returns True when it worked."""
    os.makedirs(DOWNLOADS_DIR, exist_ok=True)
    ffmpeg = _ffmpeg_location()

    clear_console()
    bar()
    kind = "audio (MP3)" if settings["audio"] else "video / image"
    print(f"{theme.ansi()}>>  Downloading {kind}{_RESET}")
    bar()

    ok = False
    try:
        ok = process_url(url, settings, ffmpeg)
    except KeyboardInterrupt:
        print(f"\n{_YELLOW}Interrupted.{_RESET}")

    print()
    bar()
    if ok:
        print(f"{_GREEN}Done.{_RESET} Saved to: {theme.color(DOWNLOADS_DIR)}")
        play_completion()
    else:
        print(f"{_RED}Nothing was downloaded.{_RESET}")
    return ok


# =========================
# SCREENS
# =========================

def _read_link():
    """Asks for ONE link. Returns "" when cancelled (ENTER on an empty line)."""
    clear_console()
    print(theme.header("----< Download Web Media >----"))
    print()
    print(f"    {theme.accent_ansi()}YouTube, Instagram, Reddit, X/Twitter, Pinterest and many other sites.{_RESET}")
    print(f"    {theme.accent_ansi()}Paste ONE link (ENTER on an empty line cancels).{_RESET}")
    print()
    return input("    Link: ").strip().strip('"')


def _choose_type(settings, link):
    """After the link: only audio or video. Up/Down choose, ENTER confirms, ESC cancels.
    Sets settings["audio"]. Returns True to start the download, False when cancelled."""
    selected = 0
    labels = ["1 >> Video (MP4)", "2 >> Audio only (MP3)"]

    while True:
        frame = [theme.header("----< Download Options >----"), ""]
        frame.append(f"    {theme.accent_ansi()}Link: {link}{_RESET}")
        frame.append("")
        for i, label in enumerate(labels):
            if i == selected:
                frame.append(f"        {theme.ansi()}➜ {label}{_RESET}")
            else:
                frame.append(f"    {label}")
        frame.append("")
        frame.append(f"    {theme.accent_ansi()}ENTER confirms. ESC cancels.{_RESET}")

        clear_console()
        print("\n".join(frame))

        key = msvcrt.getch()
        if key in (b"\x00", b"\xe0"):
            key = msvcrt.getch()
            if key == b"H":
                selected -= 1
            elif key == b"P":
                selected += 1
        elif key in (b"1", b"2"):
            selected = int(key.decode()) - 1
        elif key == b"\r":
            settings["audio"] = (selected == 1)
            return True
        elif key in (b"\x1b", b"\x08"):
            return False

        selected %= len(labels)


def media_download():
    """Whole flow: link -> options -> download -> result."""
    clear_console()
    print(theme.header("----< Download Web Media >----"))
    print()

    if not _ensure_packages():
        return

    link = _read_link()
    if not link:
        return

    settings = _new_settings()
    if not _choose_type(settings, link):
        return

    run_download(link, settings)
    bar()
    confirmation()

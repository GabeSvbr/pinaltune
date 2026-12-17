import os
import audio
import shutil
import subprocess
import sys
import importlib
import importlib.util
import threading
import msvcrt
import winsound
import termutil
import theme

_BASE_DIR = getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SOUNDS_DIR = os.path.join(_BASE_DIR, "Sounds")
DOWNLOADS_DIR = os.path.join(os.path.expanduser("~"), "Downloads", "output")


def clear_console():
    termutil.clear()


def bar():
    print(theme.bar_line())


def confirmation():
    input("     \033[32mcontinue...\033[0m")
    _play_sound_safe(os.path.join(SOUNDS_DIR, "menu_back.wav"))


def _play_sound_safe(path):
    """Plays a short UI sound if the file exists; fails silently otherwise."""
    if not os.path.exists(path):
        return
    try:
        audio.play(path)
    except Exception:
        pass


def play_completion():
    _play_sound_safe(os.path.join(SOUNDS_DIR, "completion.wav"))


def arrow_menu(title, options):
    """Simple arrow-key menu: Up/Down arrows move the selection, Enter confirms,
    Esc/Backspace cancels (returns None)."""
    selected = 1

    while True:
        frame = []
        frame.append(theme.header(title) + "\n")

        for i, option in enumerate(options, 1):
            if i == selected:
                frame.append(f"        {theme.ansi()}➜ {option}\033[0m")
            else:
                frame.append(f"    {option}")

        clear_console()
        print("\n".join(frame))

        key = msvcrt.getch()

        if key == b'\xe0':
            key = msvcrt.getch()
            if key == b'H':  # up arrow
                selected -= 1
            elif key == b'P':  # down arrow
                selected += 1

        elif key in b'123456789':
            number = int(key.decode())
            if number <= len(options):
                selected = number

        elif key == b'\r':
            return selected

        elif key in (b'\x1b', b'\x08'):
            return None

        selected = (selected - 1) % len(options) + 1


def _preload_ytdlp():
    try:
        importlib.import_module("yt_dlp")
    except Exception:
        pass  # _download imports it again and shows the error


def _ensure_ytdlp():
    """Makes sure the 'yt-dlp' package is installed (pip)."""
    if importlib.util.find_spec("yt_dlp") is not None:
        # Importing it is slow: do it in the background while the link is being pasted
        threading.Thread(target=_preload_ytdlp, daemon=True).start()
        return True
    try:
        importlib.import_module("yt_dlp")
        return True
    except ImportError:
        print(f"{theme.ansi()}>>  yt-dlp not found, installing...\033[0m")
        try:
            subprocess.run(
                [sys.executable, "-m", "pip", "install", "-U", "yt-dlp"],
                check=True
            )
            importlib.invalidate_caches()
            importlib.import_module("yt_dlp")
            return True
        except Exception as e:
            print(f"\033[31m[error] could not install yt-dlp: {e}\033[0m")
            confirmation()
            return False


def _ffmpeg_location():
    """Folder with ffmpeg.exe: the PATH first, then the copy that ani-cli installs
    (%LOCALAPPDATA%\\ffmpeg_custom). None when ffmpeg is not installed."""
    found = shutil.which("ffmpeg")
    if found:
        return os.path.dirname(found)
    base = os.path.join(os.environ.get("LOCALAPPDATA", ""), "ffmpeg_custom")
    for folder, _dirs, files in os.walk(base):
        if "ffmpeg.exe" in files:
            return folder
    return None


def _progress_hook(d):
    if d.get("status") == "downloading":
        pct = d.get("_percent_str", "").strip()
        speed = d.get("_speed_str", "").strip()
        eta = d.get("_eta_str", "").strip()
        print(f"\r{theme.ansi()}>> {pct}  {speed}  ETA {eta}   \033[0m", end="", flush=True)
    elif d.get("status") == "finished":
        print("\n\033[1;92m[ok] Download finished, processing...\033[0m")


def _download(url, audio_only=False):
    os.makedirs(DOWNLOADS_DIR, exist_ok=True)

    options = {
        "outtmpl": os.path.join(DOWNLOADS_DIR, "%(title)s.%(ext)s"),
        "progress_hooks": [_progress_hook],
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
    }

    ffmpeg = _ffmpeg_location()
    if ffmpeg:
        options["ffmpeg_location"] = ffmpeg

    if audio_only and ffmpeg:
        options.update({
            "format": "bestaudio/best",
            "postprocessors": [{
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "192",
            }],
        })
    elif audio_only:
        # No ffmpeg: converting to MP3 is impossible, so keep the audio as downloaded
        options["format"] = "bestaudio[ext=m4a]/bestaudio/best"
        print("\033[1;33m[note] ffmpeg is not installed: the audio is saved as M4A/WEBM, not MP3.\033[0m")
    elif ffmpeg:
        options.update({
            "format": "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best",
            "merge_output_format": "mp4",
        })
    else:
        # No ffmpeg: video and audio cannot be merged, so take the best single-file MP4
        options["format"] = "best[ext=mp4]/best"
        print("\033[1;33m[note] ffmpeg is not installed: the video is limited to the best single-file quality\033[0m")
        print("\033[1;33m       (usually 720p). Re-run build_exe.bat (or Setup Options > Install/Manage ani-cli) to install ffmpeg.\033[0m")

    try:
        from yt_dlp import YoutubeDL

        with YoutubeDL(options) as ydl:
            ydl.download([url])
        print(f"\033[1;92m[ok] Saved to: {DOWNLOADS_DIR}\033[0m")
        play_completion()
    except Exception as e:
        print(f"\n\033[31m[error] failed to download: {e}\033[0m")


def youtube_download():
    clear_console()
    print(theme.header("----< Download YouTube Video >----"))
    print()

    if not _ensure_ytdlp():
        return

    url = input("    Paste the video URL (or ENTER to cancel): ").strip()
    if url == "":
        return

    choice = arrow_menu(
        "----< Choose Download Type >----",
        ["1 >> Download video (MP4)", "2 >> Download audio only (MP3)"]
    )

    if choice is None:
        return

    clear_console()
    bar()
    print(f"{theme.ansi()}>>  Downloading from: \033[1;38;2;255;105;180m{url}\033[0m")
    bar()

    _download(url, audio_only=(choice == 2))

    bar()
    confirmation()

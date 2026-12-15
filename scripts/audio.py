"""
Pinaltune audio (TEST VERSION: pygame-ce mixer).

Why: winsound.PlaySound opens the file AND the audio device on every call, and has to
stop the previous sound first - that is what made the menu sounds randomly late.
Here the mixer is opened ONCE and every sound is decoded into memory the first time it is
used, so play() only hands a ready buffer to a mixer thread (no disk, no device reopen).

    audio.play(path)                    # UI sound: replaces the UI sound still playing
    audio.play_notification(path, 0.7)  # STW sound on its own channel, volume 0.0-1.0
    audio.stop_notification()

If pygame is missing or the audio device cannot be opened, everything falls back to
winsound, so the program keeps working (just without the improvement).
"""

import os
import threading

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")

try:
    import winsound
except ImportError:  # not on Windows
    winsound = None

_UI_CHANNEL = 0
_NOTIFY_CHANNEL = 1

_lock = threading.Lock()
_mixer = None          # the pygame.mixer module once it is open
_failed = False        # True after init failed: stay on winsound
_cache = {}            # path -> pygame.mixer.Sound


def _init():
    """Opens the mixer once. Returns the mixer module, or None (fall back to winsound)."""
    global _mixer, _failed
    if _mixer is not None:
        return _mixer
    if _failed:
        return None
    try:
        from pygame import mixer
        # 48 kHz stereo (the format of the sound files); a small buffer = low latency
        mixer.pre_init(48000, -16, 2, 512)
        mixer.init()
        mixer.set_num_channels(8)
        _mixer = mixer
    except Exception:
        _failed = True
    return _mixer


def _sound(path):
    """The decoded Sound for this file (loaded once). None when it cannot be loaded."""
    snd = _cache.get(path)
    if snd is None:
        snd = _mixer.Sound(path)
        _cache[path] = snd
    return snd


def _fallback(path):
    if winsound is None:
        return
    try:
        winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
    except Exception:
        pass


def _channel_play(channel, path, volume):
    with _lock:
        mixer = _init()
        if mixer is None:
            _fallback(path)
            return
        try:
            snd = _sound(path)
            ch = mixer.Channel(channel)
            ch.set_volume(volume)
            ch.play(snd)           # replaces whatever this channel was playing
        except Exception:
            _fallback(path)


def play(path):
    """UI sound. A new one replaces the previous UI sound immediately."""
    _channel_play(_UI_CHANNEL, path, 1.0)


def play_notification(path, volume):
    """STW notification sound (volume 0.0-1.0) on its own channel, so it is not cut by
    menu sounds; a new notification sound replaces the previous one."""
    if volume <= 0:
        stop_notification()
        return
    _channel_play(_NOTIFY_CHANNEL, path, max(0.0, min(1.0, volume)))


def stop_notification():
    with _lock:
        if _mixer is not None:
            try:
                _mixer.Channel(_NOTIFY_CHANNEL).stop()
            except Exception:
                pass

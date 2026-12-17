"""
Pinaltune notification popup (tkinter) - replaces the Windows toast / balloon.

    popup.show("Title", "Line 1\nLine 2")

A small dark window with a stripe in the PRIMARY theme color and the Eva icon appears in
the bottom-right corner, stays SECONDS seconds and fades out. Click = close; mouse over it
= the timer pauses. No sound here (stw_notifier.notify plays it). Several popups stack (oldest closes when MAX_STACK is hit).

Tk lives in its own thread (the tray's main thread belongs to pystray), so show() can be
called from any thread. show() waits until the window really exists and RAISES if it
could not be created - the daily check then records the error and tries again later.
"""

import ctypes
import os
import queue
import sys
import threading
import time

import theme

_BASE_DIR = getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ICON_PATH = os.path.join(_BASE_DIR, "icons", "Eva_Icon_Tray.ico")

SECONDS = 6          # time on screen
MAX_STACK = 4        # popups on screen at once
WIDTH = 380          # px at 100% scale
ICON_SIZE = 48
MARGIN = 16          # distance from the screen corner (bottom-right)
GAP = 10             # space between stacked popups
START_TIMEOUT = 10   # seconds to wait for the Tk thread

BG = "#1e1e2e"
FG = "#ffffff"
FG_DIM = "#c8c8d8"


# ------------------------------------------------------------------ helpers

def accent_color():
    """Primary theme color as '#rrggbb'. The config is re-read every time, so a color
    changed in the console shows up in the tray's next popup."""
    try:
        theme.reload()
        r, g, b = theme.THEMES[theme.get_primary_index()][1]
    except Exception:
        r, g, b = 242, 166, 190  # Soft Pink, the default primary
    if 0.299 * r + 0.587 * g + 0.114 * b < 60:  # too dark for a dark popup (e.g. Deep Shadow)
        r, g, b = (int(c + (255 - c) * 0.6) for c in (r, g, b))
    return f"#{r:02x}{g:02x}{b:02x}"


def _work_area(root):
    """(left, top, right, bottom) of the screen without the taskbar."""
    try:
        class RECT(ctypes.Structure):
            _fields_ = [("l", ctypes.c_long), ("t", ctypes.c_long),
                        ("r", ctypes.c_long), ("b", ctypes.c_long)]
        rect = RECT()
        ctypes.windll.user32.SystemParametersInfoW(0x30, 0, ctypes.byref(rect), 0)  # SPI_GETWORKAREA
        if rect.r > rect.l and rect.b > rect.t:
            return rect.l, rect.t, rect.r, rect.b
    except Exception:
        pass
    return 0, 0, root.winfo_screenwidth(), root.winfo_screenheight()


def _load_icon(px, master=None):
    """Eva_Icon_Tray.ico (largest size) as a Tk image; None when it cannot be read."""
    try:
        from PIL import Image, ImageTk
        img = Image.open(ICON_PATH)
        sizes = img.info.get("sizes") or {img.size}
        img.size = max(sizes)
        img.load()
        return ImageTk.PhotoImage(img.convert("RGBA").resize((px, px), Image.LANCZOS), master=master)
    except Exception:
        return None


# ------------------------------------------------------------------ one popup

class _Popup:
    def __init__(self, mgr, title, text, seconds, accent):
        import tkinter as tk
        s = mgr.scale
        self.mgr = mgr
        self.seconds = seconds
        self.total_ms = seconds * 1000
        self.remaining = self.total_ms
        self.last = time.monotonic()
        self.closing = False
        self.destroyed = False
        self.width = int(WIDTH * s)
        self.height = 0

        w = self.win = tk.Toplevel(mgr.root)
        w.overrideredirect(True)                # no border, not in the taskbar
        w.attributes("-topmost", True)
        w.attributes("-alpha", 0.0)
        w.configure(bg=accent)                  # the left stripe is the window background

        body = tk.Frame(w, bg=BG)
        body.pack(fill="both", expand=True, padx=(int(4 * s), 0))

        bar_h = max(2, int(3 * s))
        self.bar = tk.Canvas(body, height=bar_h, bg=BG, highlightthickness=0)
        self.bar.pack(fill="x", side="bottom")
        self.bar_fill = self.bar.create_rectangle(0, 0, 0, bar_h, fill=accent, outline="")

        inner = tk.Frame(body, bg=BG)
        inner.pack(fill="both", expand=True, padx=int(14 * s), pady=(int(12 * s), int(6 * s)))

        isz = int(ICON_SIZE * s)
        if mgr.icon_img is not None:
            ic = tk.Label(inner, image=mgr.icon_img, bg=BG)
            ic.image = mgr.icon_img
        else:  # icon file missing: plain square in the theme color
            ic = tk.Canvas(inner, width=isz, height=isz, bg=BG, highlightthickness=0)
            ic.create_rectangle(0, 0, isz, isz, fill=accent, outline="")
        ic.pack(side="left", anchor="n", padx=(0, int(12 * s)))

        wrap = self.width - int(4 * s) - int(28 * s) - isz - int(12 * s) - int(6 * s)
        txt = tk.Frame(inner, bg=BG)
        txt.pack(side="left", fill="both", expand=True)
        tk.Label(txt, text=title, font=("Segoe UI", 10, "bold"), fg=FG, bg=BG,
                 anchor="w", justify="left", wraplength=wrap).pack(fill="x")
        tk.Label(txt, text=text, font=("Segoe UI", 9), fg=FG_DIM, bg=BG,
                 anchor="w", justify="left", wraplength=wrap).pack(fill="x", pady=(int(4 * s), 0))

        self._bind_click(w)                     # a click anywhere closes it
        w.update_idletasks()
        self.height = w.winfo_reqheight()

    def _bind_click(self, widget):
        widget.bind("<Button-1>", lambda e: self.close())
        for child in widget.winfo_children():
            self._bind_click(child)

    def move(self, x, y):
        if not self.destroyed:
            self.win.geometry(f"{self.width}x{self.height}+{x}+{y}")

    def start(self):
        self._fade(0.0, 0.97, 8)
        self.last = time.monotonic()
        self._tick()

    def _fade(self, a0, a1, steps, done=None):
        def step(i=0):
            if self.destroyed:
                return
            try:
                self.win.attributes("-alpha", a0 + (a1 - a0) * i / steps)
            except Exception:
                return
            if i < steps:
                self.win.after(15, lambda: step(i + 1))
            elif done:
                done()
        step()

    def _hovered(self):
        try:
            px, py = self.win.winfo_pointerxy()
            x, y = self.win.winfo_rootx(), self.win.winfo_rooty()
            return x <= px < x + self.win.winfo_width() and y <= py < y + self.win.winfo_height()
        except Exception:
            return False

    def _tick(self):
        if self.destroyed or self.closing:
            return
        now = time.monotonic()
        dt = (now - self.last) * 1000
        self.last = now
        if self.seconds > 0:
            if not self._hovered():             # mouse over it = the time stops
                self.remaining -= dt
            frac = max(0.0, self.remaining / self.total_ms)
            self.bar.coords(self.bar_fill, 0, 0, self.bar.winfo_width() * frac, self.bar.winfo_height())
            if self.remaining <= 0:
                self.close()
                return
        self.win.after(40, self._tick)

    def close(self):
        if self.closing or self.destroyed:
            return
        self.closing = True
        self._fade(0.97, 0.0, 8, done=self._destroy)

    def _destroy(self):
        if self.destroyed:
            return
        self.destroyed = True
        try:
            self.win.destroy()
        except Exception:
            pass
        self.mgr.remove(self)


# ------------------------------------------------------------------ Tk thread

class _Manager:
    def __init__(self):
        self.q = queue.Queue()
        self.active = []
        self.root = None
        self.scale = 1.0
        self.icon_img = None
        self._ready = threading.Event()
        self._error = None
        self.thread = threading.Thread(target=self._run, name="PinaltunePopup", daemon=True)
        self.thread.start()
        if not self._ready.wait(START_TIMEOUT):
            raise RuntimeError("the popup thread did not start")
        if self._error:
            raise self._error

    def alive(self):
        return self.thread.is_alive() and self._error is None

    # called from any thread
    def show(self, title, text, seconds):
        reply = queue.Queue(1)
        self.q.put(("show", title, text, seconds, reply))
        try:
            error = reply.get(timeout=START_TIMEOUT)
        except queue.Empty:
            raise RuntimeError("the popup did not answer")
        if error is not None:
            raise error

    def close_all(self):
        self.q.put(("close_all",))

    # Tk thread only
    def _run(self):
        try:
            try:  # sharp text on high-DPI screens, for THIS thread's windows only
                ctypes.windll.user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
            except Exception:
                pass
            import tkinter as tk
            self.root = tk.Tk()
            self.root.withdraw()
            self.scale = max(1.0, self.root.winfo_fpixels("1i") / 96.0)
            self.icon_img = _load_icon(int(ICON_SIZE * self.scale), self.root)
        except Exception as e:
            self._error = e
            self._ready.set()
            return
        self._ready.set()
        self.root.after(50, self._poll)
        self.root.mainloop()

    def _poll(self):
        try:
            while True:
                msg = self.q.get_nowait()
                if msg[0] == "show":
                    reply = msg[4]
                    try:
                        self._show(msg[1], msg[2], msg[3])
                        reply.put(None)
                    except Exception as e:
                        reply.put(e)
                elif msg[0] == "close_all":
                    for p in list(self.active):
                        p.close()
        except queue.Empty:
            pass
        self.root.after(50, self._poll)

    def _show(self, title, text, seconds):
        live = [p for p in self.active if not p.closing]
        while len(live) >= MAX_STACK:
            live.pop(0).close()
        popup = _Popup(self, title, text, seconds, accent_color())
        self.active.append(popup)
        self.relayout()
        popup.start()

    def remove(self, popup):
        if popup in self.active:
            self.active.remove(popup)
        self.relayout()

    def relayout(self):
        left, top, right, bottom = _work_area(self.root)
        margin, gap = int(MARGIN * self.scale), int(GAP * self.scale)
        cursor = bottom - margin
        for p in reversed(self.active):         # newest sits in the corner, older ones above it
            cursor -= p.height
            p.move(right - margin - p.width, cursor)
            cursor -= gap


# ------------------------------------------------------------------ public API

_manager = None
_lock = threading.Lock()


def show(title, text, seconds=None):
    """Shows the popup. Raises if it could not be shown (no Tk, thread died...)."""
    global _manager
    with _lock:
        if _manager is None or not _manager.alive():
            _manager = _Manager()
        mgr = _manager
    mgr.show(title, text, SECONDS if seconds is None else seconds)


def close_all():
    """Closes every popup on screen."""
    with _lock:
        mgr = _manager
    if mgr is not None and mgr.alive():
        mgr.close_all()

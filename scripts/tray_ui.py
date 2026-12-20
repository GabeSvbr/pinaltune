"""
Pinaltune tray UI: the custom (Epic-launcher style) right-click menu.

  * RIGHT click on the tray icon -> compact menu: Open Pinaltune / Download Web Media /
                                    STW Notifications / Boot on startup / Exit Tray
  * LEFT click                   -> no interface: tray.py just opens Pinaltune
  * the tray icon gets a green "online" status dot (render_icon)

Adapted from tray_examples.py. pystray only owns the icon (tray.py overrides _on_notify and calls
TrayUI.show_menu). The window is tkinter, in ITS OWN thread (the pystray thread is busy with the
Windows message loop, and popup.py has another Tk thread for the notification popups), fed
through a queue because Tk is not thread-safe. If tkinter cannot start, TrayUI.error is set and
tray.py falls back to pystray's native menu, so the tray always works.

UI_SCALE (below) resizes everything: 1.0 = big, 0.85 = default, 0.75 = small.
"""

import ctypes
import queue
import sys
import threading
import time
import tkinter as tk

from PIL import Image, ImageDraw, ImageFont

WIN = sys.platform == "win32"

# ============================================================== DPI / Windows helpers

if WIN:  # must run before the first Tk window, or everything is blurry on scaled screens
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def _dpi_scale():
    if WIN:
        try:
            return ctypes.windll.user32.GetDpiForSystem() / 96
        except Exception:
            pass
    return 1.0


SCALE = _dpi_scale()


UI_SCALE = 0.85  # size of everything (menu, panel, text). 1.0 = big, 0.8 = small. Change here.


def px(n):
    """Pixels at 100% scale -> real pixels on this screen (DPI scale x UI_SCALE)."""
    return max(1, int(round(n * SCALE * UI_SCALE)))


class _RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


class _POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


def cursor_pos(root=None):
    if WIN:
        pt = _POINT()
        ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
        return pt.x, pt.y
    return root.winfo_pointerxy() if root else (0, 0)


def work_area(root):
    """Screen area without the taskbar: (left, top, right, bottom)."""
    if WIN:
        rect = _RECT()
        if ctypes.windll.user32.SystemParametersInfoW(0x30, 0, ctypes.byref(rect), 0):  # SPI_GETWORKAREA
            return rect.left, rect.top, rect.right, rect.bottom
    return 0, 0, root.winfo_screenwidth(), root.winfo_screenheight()


def mouse_button_down():
    """True while any mouse button is held (left, right or middle)."""
    if not WIN:
        return False
    state = ctypes.windll.user32.GetAsyncKeyState
    return any(state(vk) & 0x8000 for vk in (0x01, 0x02, 0x04))


def round_window(win, radius):
    """Rounded corners: native on Windows 11, a window region on Windows 10."""
    if not WIN:
        return
    try:
        win.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id()) or win.winfo_id()
        pref = ctypes.c_int(2)  # DWMWCP_ROUND
        if ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(pref), 4) == 0:
            return
        w, h = win.winfo_width(), win.winfo_height()
        region = ctypes.windll.gdi32.CreateRoundRectRgn(0, 0, w + 1, h + 1, radius * 2, radius * 2)
        ctypes.windll.user32.SetWindowRgn(hwnd, region, True)
    except Exception:
        pass


# ============================================================== themes

THEMES = {
    # Epic Games Launcher: near-black panels, Epic blue accent, flat square-ish controls
    "epic": dict(
        bg="#1c1c20", panel="#26262b", hover="#2f2f36", border="#35353d",
        text="#ffffff", dim="#a0a0aa", accent="#0078f2", accent_hover="#2b92ff",
        danger="#ff5c5c", off="#4a4a53", radius=8, row_pad=7, font="Segoe UI", row_size=14,
        menu_bg="#2b2b2e", menu_hover="#3b3b40", menu_border="#3f3f44",
    ),
    # Steam: blue-grey, compact rows, thin separators
    "steam": dict(
        bg="#171a21", panel="#1f2430", hover="#3d4450", border="#2a2f3a",
        text="#dcdedf", dim="#8b929a", accent="#1a9fff", accent_hover="#4db8ff",
        danger="#ff6b6b", off="#3a414d", radius=4, row_pad=5, font="Segoe UI", row_size=13,
        menu_bg="#171a21", menu_hover="#3d4450", menu_border="#2a2f3a",
    ),
}
ICON_FONT = "Segoe MDL2 Assets"  # glyph icons that ship with Windows 10/11


def shade(color, amount):
    """Lighten (amount > 0) or darken (amount < 0) a #rrggbb color."""
    r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
    f = (lambda c: int(c + (255 - c) * amount)) if amount > 0 else (lambda c: int(c * (1 + amount)))
    return "#%02x%02x%02x" % (f(r), f(g), f(b))


def font(theme, size, bold=False):
    return (theme["font"], -px(size), "bold" if bold else "normal")


def paint(widget, color):
    """Set the background of a widget and all its children (hover effect)."""
    try:
        widget.configure(bg=color)
    except tk.TclError:
        pass
    for child in widget.winfo_children():
        paint(child, color)


def bind_tree(widget, sequence, callback):
    widget.bind(sequence, callback, add="+")
    for child in widget.winfo_children():
        bind_tree(child, sequence, callback)


def pointer_inside(widget):
    x, y = widget.winfo_pointerxy()
    under = widget.winfo_containing(x, y)
    while under is not None:
        if under is widget:
            return True
        under = under.master
    return False




STATE_COLORS = {"online": "#2ecc71", "working": "#f5a623", "error": "#ff4d4d", "paused": "#8e8e99"}


def render_icon(base, state=None, badge=0, tick=0):
    """Tray icon with a status dot (bottom-right), a spinner ring while 'working' and a red
    counter badge (top-right). 4x supersampled so the edges are smooth at 16-32 px."""
    s = 64
    k = 4
    img = base.resize((s * k, s * k)).copy()
    d = ImageDraw.Draw(img)
    if state == "working":  # rotating arc around the icon
        a0 = (tick * 30) % 360
        d.arc((4 * k, 4 * k, (s - 4) * k, (s - 4) * k), a0, a0 + 100, fill=STATE_COLORS["working"], width=5 * k)
    if state:
        r = 12 * k
        cx, cy = (s - 13) * k, (s - 13) * k
        d.ellipse((cx - r - 3 * k, cy - r - 3 * k, cx + r + 3 * k, cy + r + 3 * k), fill=(20, 20, 24, 255))
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=STATE_COLORS.get(state, "#ffffff"))
    if badge:
        r = 14 * k
        cx, cy = (s - 15) * k, 15 * k
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill="#e5342d", outline="white", width=2 * k)
        try:
            f = ImageFont.truetype("segoeuib.ttf", 20 * k)
        except Exception:
            f = ImageFont.load_default()
        d.text((cx, cy), str(min(badge, 9)) + ("+" if badge > 9 else ""), font=f, fill="white", anchor="mm")
    return img.resize((s, s), Image.LANCZOS)


# ============================================================== widgets

# ============================================================== popups

MENU_GAP = 4  # px (at 100%) between the popup and the taskbar / screen edge


def place(root, pos, w, h):
    """Where a w x h popup goes, like the native tray menu: it sits right ABOVE the taskbar
    (never over the icons), with its left edge at the cursor - or its right edge when it would
    not fit. Also works with the taskbar on the top / left / right, and with the icon inside the
    Windows 11 overflow flyout (the menu then opens above / below the cursor)."""
    left, top, right, bottom = work_area(root)
    gap, cx, cy = px(MENU_GAP), *pos
    if cx > right:                       # taskbar on the right
        x = right - w - gap
    elif cx < left:                      # taskbar on the left
        x = left + gap
    else:
        x = cx if cx + w <= right - gap else cx - w
    if cy > bottom:                      # taskbar at the bottom (the usual case)
        y = bottom - h - gap
    elif cy < top:                       # taskbar at the top
        y = top + gap
    else:                                # icon inside the overflow flyout: above the cursor
        y = cy - h - gap if cy - h - gap >= top else cy + gap
    return (min(max(x, left + gap), max(right - w - gap, left + gap)),
            min(max(y, top + gap), max(bottom - h - gap, top + gap)))


class Popup(tk.Toplevel):
    """Frameless, topmost window with fade-in animation, rounded corners and
    click-outside / Esc to close. Subclasses implement build()."""

    WIDTH = 280

    def __init__(self, root, theme):
        super().__init__(root)
        self.root, self.th = root, theme
        self.alive, self.on_closed, self._born, self._was_down = True, None, 0.0, True
        self.withdraw()
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.configure(bg=theme["border"])
        self.body = tk.Frame(self, bg=theme["bg"])
        self.body.pack(padx=1, pady=1, fill="both", expand=True)
        tk.Frame(self.body, width=px(self.WIDTH), height=1, bg=theme["bg"]).pack()  # fixes the width
        self.bind("<Escape>", lambda e: self.close())

    def build(self):
        raise NotImplementedError

    def open_near(self, pos):
        self.build()
        self.update_idletasks()
        w, h = self.winfo_reqwidth(), self.winfo_reqheight()
        self._x, self._y = place(self.root, pos, w, h)
        self.geometry(f"{w}x{h}+{self._x}+{self._y}")
        self.attributes("-alpha", 0.0)
        self.deiconify()
        round_window(self, px(self.th["radius"]))
        self.focus_force()
        self._born = time.monotonic()
        self._fade_in(0)
        self.after(30, self._watch)

    def _fade_in(self, step, steps=8):
        if not self.alive:
            return
        t = 1 - (1 - (step + 1) / steps) ** 2  # ease-out
        self.attributes("-alpha", t)
        if step + 1 < steps:
            self.after(14, self._fade_in, step + 1)

    def _watch(self):
        """Close when a mouse button goes down outside the window."""
        if not self.alive:
            return
        down = mouse_button_down()
        # only a NEW button press counts (dragging the slider out of the window must not close it)
        if down and not self._was_down and time.monotonic() - self._born > 0.25:
            x, y = cursor_pos(self.root)
            if not (self.winfo_rootx() <= x <= self.winfo_rootx() + self.winfo_width()
                    and self.winfo_rooty() <= y <= self.winfo_rooty() + self.winfo_height()):
                self.close()
                return
        self._was_down = down
        self.after(30, self._watch)

    def close(self):
        if not self.alive:
            return
        self.alive = False
        if self.on_closed:
            self.on_closed()
        self._fade_out(5)

    def _fade_out(self, steps):
        try:
            if steps <= 0:
                self.destroy()
                return
            self.attributes("-alpha", steps / 6)
            self.after(12, self._fade_out, steps - 1)
        except tk.TclError:
            pass


class MenuPopup(Popup):
    """Compact right-click menu in the Epic launcher style: no header, no icons, text rows with
    a full-width hover, thin separators between sections.  `items` is a list of dicts:
         {"label", "action"}                                  plain row (closes the menu)
         {"label", "action", "toggle": callable -> bool}      row with a check mark on the right
                                                              (stays open and updates in place)
         {"separator": True}                                  line between sections"""

    WIDTH = 210

    def __init__(self, root, theme, items):
        self.items = items
        # the menu has its own (lighter) palette, like the Epic launcher's context menu
        palette = dict(theme, bg=theme["menu_bg"], hover=theme["menu_hover"], border=theme["menu_border"])
        super().__init__(root, palette)

    def build(self):
        tk.Frame(self.body, height=px(5), bg=self.th["bg"]).pack()
        for item in self.items:
            if item.get("separator"):
                tk.Frame(self.body, height=1, bg=self.th["border"]).pack(fill="x", padx=px(6), pady=px(4))
            else:
                self._row(item)
        tk.Frame(self.body, height=px(5), bg=self.th["bg"]).pack()

    def _row(self, item):
        th = self.th
        row = tk.Frame(self.body, bg=th["bg"], cursor="hand2")
        row.pack(fill="x", padx=px(5))
        tk.Label(row, text=item["label"], font=font(th, th["row_size"]), bg=th["bg"], fg=th["text"],
                 anchor="w").pack(side="left", fill="x", expand=True, padx=(px(11), 0),
                                  pady=px(th["row_pad"]))
        check = None
        if item.get("toggle"):
            check = tk.Label(row, font=(ICON_FONT, -px(13)), bg=th["bg"], fg=th["accent"], width=3)
            check.pack(side="right", padx=(0, px(4)))
            check.configure(text="\uE73E" if item["toggle"]() else "")

        def enter(_e):
            paint(row, th["hover"])

        def leave(_e):
            self.after(1, lambda: None if pointer_inside(row) else paint(row, th["bg"]))

        def click(_e):
            if not pointer_inside(row):
                return
            if check is not None:  # toggles stay open and update in place
                item["action"]()
                check.configure(text="\uE73E" if item["toggle"]() else "")
            else:
                self.close()
                if item.get("action"):
                    self.root.after(120, item["action"])

        bind_tree(row, "<Enter>", enter)
        row.bind("<Leave>", leave)
        bind_tree(row, "<ButtonRelease-1>", click)


class PopupManager:
    """One popup at a time. Clicking the tray icon again closes it (toggle). The outside-click
    watcher already closed it on button DOWN, so a reopen within 350 ms is ignored."""

    def __init__(self, root):
        self.root, self.current, self.kind = root, None, None
        self.closed_at, self.closed_kind = 0.0, None

    def toggle(self, kind, factory, pos):
        if self.current is not None and self.current.alive:
            was = self.kind
            self.current.close()
            if was == kind:
                return
        elif self.closed_kind == kind and time.monotonic() - self.closed_at < 0.35:
            return
        popup = factory()
        popup.on_closed = lambda: self._closed(kind)
        self.current, self.kind = popup, kind
        popup.open_near(pos)

    def _closed(self, kind):
        self.closed_at, self.closed_kind = time.monotonic(), kind


WM_LBUTTONUP, WM_RBUTTONUP = 0x0202, 0x0205


def menu_items(hooks):
    """Three sections, as in the Epic launcher menu."""
    return [
        {"label": "Open Pinaltune", "action": hooks.open_manager},
        {"separator": True},
        {"label": "Download Web Media", "action": hooks.download_video},
        {"label": "STW Daily Missions", "action": hooks.daily_missions},
        {"separator": True},
        {"label": "Boot on Startup", "toggle": hooks.startup_enabled, "action": hooks.toggle_startup},
        {"separator": True},
        {"label": "Exit Tray", "action": hooks.exit},
    ]


# ============================================================== TrayUI (Tk thread + queue)

class TrayUI:
    """Owns the Tk thread. hooks must provide: stw_enabled(), startup_enabled(), toggle_stw(),
    toggle_startup(), open_manager(), download_video(), exit().
    show_menu may be called from ANY thread.

    The Tk thread (about 20-25 MB of RAM) is NOT started with the tray: it starts the first time
    the menu is opened, so an idle tray stays small."""

    def __init__(self, hooks, theme="epic"):
        self.hooks, self.theme = hooks, THEMES[theme]
        self.error = None
        self._jobs = queue.Queue()
        self._ready = threading.Event()
        self._thread = None
        self._start_lock = threading.Lock()

    def _ensure_started(self):
        """Starts the Tk thread on first use. Returns True when it is running."""
        with self._start_lock:
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name="PinaltuneTrayUI", daemon=True)
                self._thread.start()
                self._ready.wait(10)
                if not self._ready.is_set() and self.error is None:
                    self.error = RuntimeError("tray UI did not start")
        return self.error is None

    @property
    def ok(self):
        return self.error is None

    def _run(self):
        try:
            self.root = tk.Tk()
            self.root.withdraw()
            self.manager = PopupManager(self.root)
        except Exception as e:
            self.error = e
            self._ready.set()
            return
        self._ready.set()
        self.root.after(30, self._pump)
        self.root.mainloop()

    def _pump(self):
        while True:
            try:
                self._jobs.get_nowait()()
            except queue.Empty:
                break
            except Exception:
                pass  # a broken popup must never kill the Tk thread
        self.root.after(30, self._pump)

    def show_menu(self, pos):
        """Opens the menu. Returns False when the Tk thread could not start (the caller then
        falls back to the native menu)."""
        if not self._ensure_started():
            return False
        self._jobs.put(lambda: self.manager.toggle(
            "menu", lambda: MenuPopup(self.root, self.theme, menu_items(self.hooks)), pos))
        return True



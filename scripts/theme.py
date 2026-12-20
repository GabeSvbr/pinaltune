import json
import os

# Every color the user can pick (for both the primary and the auxiliary color).
THEMES = [
    ("Purple", (124, 77, 255)),
    ("Blue", (0, 140, 255)),
    ("Cyan", (0, 220, 220)),
    ("Green", (50, 205, 100)),
    ("Lime", (170, 255, 0)),
    ("Yellow", (255, 210, 0)),
    ("Orange", (255, 140, 0)),
    ("Red", (255, 60, 70)),
    ("Pink", (255, 70, 170)),
    ("White", (235, 235, 235)),
    ("Gold", (255, 190, 60)),
    ("Lavender", (190, 120, 255)),
    ("Turquoise", (64, 224, 208)),
    ("Coral", (255, 127, 80)),
    ("Light Gold", (255, 215, 0)),
    ("Dark Green", (34, 139, 34)),
    ("Magenta", (255, 0, 255)),
    ("Salmon", (250, 128, 114)),
    ("Violet", (238, 130, 238)),
    ("Light Pink", (255, 182, 193)),
    ("Orchid", (218, 112, 214)),
    ("Deep Shadow", (18, 18, 22)),          # #121216
    ("Pearl White", (244, 241, 246)),       # #F4F1F6
    ("Crimson Markdown", (214, 48, 76)),    # #D6304C
    ("Soft Pink", (242, 166, 190)),         # #F2A6BE
    ("Gray Fog", (148, 152, 166)),          # #9498A6
]

DEFAULT_PRIMARY = "Soft Pink"
DEFAULT_ACCENT = "Crimson Markdown"

# Before v2.6.3 the config stored only an index into the old (Portuguese) list.
# This maps those indexes to the new English names so a saved choice is not lost.
# None = that color was removed, so the default is used instead.
_LEGACY_THEMES = [
    "Purple", "Blue", "Cyan", "Green", "Lime", "Yellow", "Orange", "Red", "Pink",
    "White", "Gold", "Lavender", "Turquoise", "Coral", "Light Gold", "Dark Green",
    None,  # Azul Claro (removed)
    "Magenta",
    None,  # Ciano Escuro (removed)
    "Salmon", "Violet",
    None,  # Teal (removed)
    None,  # Oliva (removed)
    None,  # Marinho (removed)
    None,  # Peru (removed)
    "Light Pink",
    None,  # Verde Limao (removed)
    None,  # Ciano Medio (removed)
    "Orchid",
    None,  # Tomato (removed)
]

_CONFIG_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "Pinaltune")
_CONFIG_FILE = os.path.join(_CONFIG_DIR, "config.json")

_NAMES = [name for name, _ in THEMES]

_cache = None  # config.json is read once, not on every color print


def reload():
    """Forgets the cached config, so the next read sees a color changed by another
    process (the tray's popup uses this to follow the theme chosen in the console)."""
    global _cache
    _cache = None


def _index_of(name, fallback):
    try:
        return _NAMES.index(name)
    except ValueError:
        return _NAMES.index(fallback)


def _load():
    """Returns {"primary": index, "accent": index} (read once, then cached)."""
    global _cache
    if _cache is not None:
        return _cache

    primary = _index_of(DEFAULT_PRIMARY, DEFAULT_PRIMARY)
    accent = _index_of(DEFAULT_ACCENT, DEFAULT_ACCENT)
    try:
        with open(_CONFIG_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if "primary" in data or "accent" in data:
            primary = _index_of(data.get("primary"), DEFAULT_PRIMARY)
            accent = _index_of(data.get("accent"), DEFAULT_ACCENT)
        elif "theme" in data:  # config written by v2.6.2 or older
            legacy = int(data["theme"])
            if 0 <= legacy < len(_LEGACY_THEMES) and _LEGACY_THEMES[legacy]:
                primary = _index_of(_LEGACY_THEMES[legacy], DEFAULT_PRIMARY)
    except Exception:
        pass

    _cache = {"primary": primary, "accent": accent}
    return _cache


def _save():
    state = _load()
    data = _read_raw()
    data.pop("theme", None)  # legacy key (v2.6.2 or older)
    data["primary"] = _NAMES[state["primary"]]
    data["accent"] = _NAMES[state["accent"]]
    _write_raw(data)


def _read_raw():
    try:
        with open(_CONFIG_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _write_raw(data):
    os.makedirs(_CONFIG_DIR, exist_ok=True)
    with open(_CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f)


def get_setting(key, default=None):
    """Any other value kept in config.json (besides the colors)."""
    return _read_raw().get(key, default)


def set_setting(key, value):
    data = _read_raw()
    data[key] = value
    _write_raw(data)


def get_primary_index():
    return _load()["primary"]


def get_accent_index():
    return _load()["accent"]


def set_primary_index(index):
    _load()["primary"] = int(index)
    _save()


def set_accent_index(index):
    _load()["accent"] = int(index)
    _save()


def primary_name():
    return THEMES[get_primary_index()][0]


def accent_name():
    return THEMES[get_accent_index()][0]


def _ansi_rgb(rgb):
    r, g, b = rgb
    return f"\033[1;38;2;{r};{g};{b}m"


def ansi_for(index):
    """Bold ANSI code for one specific color of the list (used to preview each color)."""
    return _ansi_rgb(THEMES[index][1])


def ansi():
    """Bold ANSI code of the PRIMARY color."""
    return _ansi_rgb(THEMES[get_primary_index()][1])


def accent_ansi():
    """Bold ANSI code of the AUXILIARY color."""
    return _ansi_rgb(THEMES[get_accent_index()][1])


def color(text):
    """Text in the primary color."""
    return f"{ansi()}{text}\033[0m"


def accent(text):
    """Text in the auxiliary color."""
    return f"{accent_ansi()}{text}\033[0m"


BAR_WIDTH = 64


def bar_line():
    """The menu bar: bold auxiliary-color '=' line."""
    return accent("=" * BAR_WIDTH)


def header(title, title_ansi=None):
    """Header of every menu / screen: bold title (primary color, or title_ansi) with an
    auxiliary-color bar above AND below it. Same look as the menus."""
    code = title_ansi or ansi()
    bars = bar_line()
    return f"{bars}\n{code}{title}\033[0m\n{bars}"

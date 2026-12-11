import json
import os

THEMES = [
    ("Roxo", (124, 77, 255)),
    ("Azul", (0, 140, 255)),
    ("Ciano", (0, 220, 220)),
    ("Verde", (50, 205, 100)),
    ("Lima", (170, 255, 0)),
    ("Amarelo", (255, 210, 0)),
    ("Laranja", (255, 140, 0)),
    ("Vermelho", (255, 60, 70)),
    ("Rosa", (255, 70, 170)),
    ("Branco", (235, 235, 235)),
    ("Dourado", (255, 190, 60)),
    ("Lavanda", (190, 120, 255)),
    ("Turquesa", (64, 224, 208)),
    ("Coral", (255, 127, 80)),
    ("Ouro Claro", (255, 215, 0)),
    ("Verde Escuro", (34, 139, 34)),
    ("Azul Claro", (173, 216, 230)),
    ("Magenta", (255, 0, 255)),
    ("Ciano Escuro", (0, 139, 139)),
    ("Salmon", (250, 128, 114)),
    ("Violeta", (238, 130, 238)),
    ("Teal", (0, 128, 128)),
    ("Oliva", (128, 128, 0)),
    ("Marinho", (0, 0, 128)),
    ("Peru", (205, 133, 63)),
    ("Rosa Claro", (255, 182, 193)),
    ("Verde Limão", (50, 205, 50)),
    ("Ciano Médio", (64, 224, 208)),
    ("Orquídea", (218, 112, 214)),
    ("Tomato", (255, 99, 71)),
]

_CONFIG_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "Pinaltune")
_CONFIG_FILE = os.path.join(_CONFIG_DIR, "config.json")


_cached_index = None  # config.json is read once, not on every color print


def get_theme_index():
    global _cached_index
    if _cached_index is not None:
        return _cached_index
    index = 0
    try:
        with open(_CONFIG_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        candidate = int(data.get("theme", 0))
        if 0 <= candidate < len(THEMES):
            index = candidate
    except Exception:
        pass
    _cached_index = index
    return index


def set_theme_index(index):
    global _cached_index
    os.makedirs(_CONFIG_DIR, exist_ok=True)
    with open(_CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump({"theme": int(index)}, f)
    _cached_index = int(index)


def get_rgb():
    return THEMES[get_theme_index()][1]


def ansi():
    r, g, b = get_rgb()
    return f"\033[1;38;2;{r};{g};{b}m"


def color(text):
    return f"{ansi()}{text}\033[0m"

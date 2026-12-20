import os, time, msvcrt, winsound, subprocess, sys, ctypes, shutil
from datetime import datetime

version = "2.8.3"

# The 'scripts' folder sits next to this file (or inside the packaged .exe)
_BASE_DIR = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_BASE_DIR, "scripts"))

import termutil
import audio


def confirmation():
    answer = input("     \033[32mcontinue...\033[0m")
    play_sound("Sounds/menu_back.wav")
    

def setup_taskbar():
    """Configure Windows taskbar to recognize and display Pinaltune.
    This allows the app to appear in the taskbar and be pinned."""
    try:
        # Set AppUserModelID so Windows recognizes the app
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Pinaltune.Manager")
    except Exception as e:
        # Silent fail if not supported
        pass


# "--media" (older versions: "--youtube"): started by the tray's "Download Web Media". Only the
# download screen runs, and it does not need administrator rights (no UAC).
MEDIA_MODE = "--media" in sys.argv or "--youtube" in sys.argv

# "--admin-task <name>": a second, elevated copy started by scripts/elevate.py for the few things
# that need Administrator (the normal program does NOT run as admin any more).
ADMIN_TASK = None
if "--admin-task" in sys.argv and sys.argv.index("--admin-task") + 1 < len(sys.argv):
    ADMIN_TASK = sys.argv[sys.argv.index("--admin-task") + 1]

if MEDIA_MODE:
    _title = "Pinaltune - Download Web Media"
elif ADMIN_TASK:
    _title = "Pinaltune - Administrator task"
else:
    _title = f"PinalTune v{version}"
termutil.set_title(_title)
termutil.enable_vt()
termutil.force_bold_font()  # bold text also in the classic cmd window (not only Windows Terminal)
setup_taskbar()
termutil.set_window_icon(os.path.join(_BASE_DIR, "icons", "Eva_Icon_Main.ico"))

if MEDIA_MODE:
    import media_downloader
    try:
        media_downloader.media_download()
    except Exception:
        import traceback
        traceback.print_exc()
        input("     continue...")
    sys.exit(0)

import windows_debloat, setup_menu, media_downloader, ani_cli
import theme
import stw_notifier, integration, fastfetch_tool, builtin_info, winclip, elevate


def clear_console():
    termutil.clear()


volume = 20 # default volume (%)


def resource_path(relative_path):
    """Resolve the path whether running the .py or the packaged .exe (PyInstaller)."""
    return os.path.join(_BASE_DIR, relative_path)


def set_system_volume(percent):
    """Adjusts Windows audio output volume (0-100%)."""
    global volume
    percent = max(0, min(100, percent))
    volume = percent
    level = int(percent / 100 * 0xFFFF)
    combined = level | (level << 16)
    try:
        ctypes.windll.winmm.waveOutSetVolume(0, combined)
    except Exception as e:
        print(f"\033[1;31m[warning] could not adjust volume: {e}\033[0m")


def adjust_volume_relative(delta):
    set_system_volume(volume + delta)


def adjust_volume(title="Volume Menu", current=None, setter=None):
    """Volume prompt (0-100). With no arguments it sets the main (menu) volume; the STW
    Notification Volume uses the same screen with its own current value and setter."""
    if setter is None:
        current, setter = volume, set_system_volume
    clear_console()
    print(sub_header(f"----< {title} >----"))
    print()
    print(f"    {theme.ansi()}--> Current volume: {current}%\033[0m")
    print(f"    {theme.accent_ansi()}Enter the new volume (0-100) or ENTER to cancel:\033[0m")
    print()
    entry = input("    Volume: ").strip()
    if entry == "":
        return
    try:
        new_volume = int(entry)
    except ValueError:
        print("\033[31mInvalid value.\033[0m")
        time.sleep(0.8)
        return
    if not (0 <= new_volume <= 100):
        print("\033[31mVolume must be between 0 and 100.\033[0m")
        time.sleep(0.8)
        return
    new_volume = setter(new_volume)
    print(f"\033[1;92mVolume set to {new_volume}%\033[0m")
    time.sleep(0.6)


def adjust_notification_volume_relative(delta):
    """Left/right arrows on 'Notification Volume': changes it and previews the sound."""
    stw_notifier.set_volume(stw_notifier.get_volume() + delta)
    stw_notifier.play_sound_preview()


# =========================
# FUNCTIONS
# =========================



BAR_WIDTH = theme.BAR_WIDTH


def bar():
    """The menu bar: bold auxiliary color, same as the bars around the menu titles."""
    print(theme.accent("=" * BAR_WIDTH))


def play_sound(path):
    path_full = resource_path(path)
    if not os.path.exists(path_full):
        print(f"\033[1;31m[warning] sound not found: {path_full}\033[0m")
        return
    try:
        audio.play(path_full)
    except Exception as e:
        print(f"\033[1;31m[warning] failed to play sound ({path_full}): {e}\033[0m")


def main_header():
    """Header of the main menu."""
    return sub_header(f"----< Pinalto's Windows Manager |  v{version} >----")


def sub_header(title):
    """Header of the main menu and of every submenu / screen: a bold primary-color title
    with a bold auxiliary-color bar above AND below it."""
    return theme.header(title)


def menu(title, options, header=None, start=1):
    selected = start

    while True:
        items = options() if callable(options) else options

        frame = []

        frame.append((header() if header else sub_header(title)) + "\n")

        for i, option in enumerate(items, 1):
            if i == selected:
                if "Shutdown /s /f /t 0" in option:
                    frame.append(f"        \033[1;38;2;255;0;0m➜ {option}\033[0m")
                elif "Exit" in option or "Delete Pinaltune" in option:
                    frame.append(f"        \033[1;38;2;255;0;0m➜ {option}\033[0m")
                elif "Volume" in option or "Info" in option or "Dev Options" in option:
                    frame.append(f"        {theme.accent_ansi()}➜ {option}\033[0m")
                else:
                    frame.append(f"        {theme.ansi()}➜ {option}\033[0m")
            else:
                frame.append(f"    {option}")

        clear_console()
        print("\n".join(frame))

        key = msvcrt.getch()

        if key == b'\xe0':
            key = msvcrt.getch()

            if key == b'H':
                play_sound(r"Sounds/menu_down_up.wav")
                selected -= 1

            elif key == b'P':
                play_sound(r"Sounds/menu_down_up.wav")
                selected += 1

            elif key == b'K':  # left arrow
                if "Notification Volume" in items[selected - 1]:
                    adjust_notification_volume_relative(-10)
                elif "Volume" in items[selected - 1]:
                    adjust_volume_relative(-10)
                    play_sound(r"Sounds/menu_down_up.wav")
                else:
                    play_sound(r"Sounds/menu_back.wav")
                    return None

            elif key == b'M':  # right arrow
                if "Notification Volume" in items[selected - 1]:
                    adjust_notification_volume_relative(10)
                elif "Volume" in items[selected - 1]:
                    adjust_volume_relative(10)
                    play_sound(r"Sounds/menu_down_up.wav")
                else:
                    play_sound(r"Sounds/select.wav")
                    return selected

        elif key in b'123456789':
            number = int(key.decode())

            if number <= len(items):
                selected = number

        elif key == b'0' and len(items) >= 10:
            selected = 10

        elif key == b'\r':
            play_sound(r"Sounds/select.wav")
            return selected

        elif key in (b'\x1b', b'\x08'):
            play_sound("Sounds/menu_back.wav")
            return None

        selected = (selected - 1) % len(items) + 1

# =========================
# MENUS
# =========================

def build_options():
    return [
        "1 >> Update Windows",
        "2 >> Setup Options",
        "3 >> Features",
        "4 >> List Machine Components",
        "5 >> Refresh Windows Explorer",
        f"6 >> Volume ({volume}%)",
        "7 >> Info",
        "8 >> Dev Options",
        "9 >> Shutdown /s /f /t 0",
        "10 >> Exit"
    ]


def build_setup_options():
    return [
        "1 >> Pinalto's Config",
        "2 >> irm https://christitus.com/win | iex",
        "3 >> & ([scriptblock]::Create((irm https://debloat.raphi.re/)))",
        "4 >> Create Shortcuts (Desktop + Start Menu)",
        "5 >> Machine Diagnostics",
        "6 >> Install/Manage ani-cli",
        f"7 >> {setup_menu.autostart_label()}",
        f"8 >> {setup_menu.stw_label()}",
        "9 >> Delete Pinaltune"
    ]


customization_options = [
    "1 >> Test Sounds",
    "2 >> Menu Colors",
    "3 >> Copy Git Clone",
    "4 >> STW Notification Options",
    "5 >> Uninstall fastfetch (winget)",
    "6 >> What's New (this version)"
]

def build_stw_options():
    return [
        "1 >> Notification: with V-Bucks missions (fake)",
        "2 >> Notification: no V-Bucks missions (fake)",
        "3 >> Notification: real data from the site",
        "4 >> Run the tray's daily check now",
        "5 >> Show STW status",
        "6 >> Notification: stack test (5 popups)",
        f"7 >> Notification Volume ({stw_notifier.get_volume()}%)",
        f"8 >> {setup_menu.stw_sound_label()}",
    ]

media_options = [
    "1 >> ani-cli",
    "2 >> Download Web Media",
    "3 >> STW Daily Missions Helper"
]

sound_files = [
    "menu_in.wav",
    "Sounds_dots.wav",
    "v_cut.wav",
    "menu_back.wav",
    "intro_load.wav",
    "menu_down_up.wav",
    "select.wav",
    "completion.wav",
]


def all_sound_files():
    """Every sound in the Test Sounds menu: the known ones first, then any other .wav
    found in the Sounds folder, so a newly added sound shows up here without editing code."""
    found = []
    try:
        found = sorted(f for f in os.listdir(resource_path("Sounds")) if f.lower().endswith(".wav"))
    except OSError:
        pass
    known = {name.lower() for name in sound_files}
    return sound_files + [f for f in found if f.lower() not in known]


def silent_menu(title, options, navigation_sounds=False, start=1, item_ansi=None):
    """Menu with optional navigation sounds.
    item_ansi(i) -> ANSI code used for the highlighted item i (0-based); default is the primary color."""
    selected = start

    while True:
        items = options() if callable(options) else options

        frame = []

        frame.append(sub_header(title) + "\n")

        for i, option in enumerate(items, 1):
            if i == selected:
                code = item_ansi(i - 1) if item_ansi else theme.ansi()
                frame.append(f"        {code}➜ {option}\033[0m")
            else:
                frame.append(f"    {option}")

        clear_console()
        print("\n".join(frame))

        key = msvcrt.getch()

        if key == b'\xe0':
            key = msvcrt.getch()
            if key == b'H':
                selected -= 1
                if navigation_sounds:
                    play_sound(r"Sounds/menu_down_up.wav")
            elif key == b'P':
                selected += 1
                if navigation_sounds:
                    play_sound(r"Sounds/menu_down_up.wav")
            elif key == b'K':
                if navigation_sounds:
                    play_sound(r"Sounds/menu_back.wav")
                return None
            elif key == b'M':
                if navigation_sounds:
                    play_sound(r"Sounds/select.wav")
                return selected

        elif key in b'123456789':
            number = int(key.decode())
            if number <= len(items):
                selected = number
                if navigation_sounds:
                    play_sound(r"Sounds/menu_down_up.wav")

        elif key == b'0' and len(items) >= 10:
            selected = 10
            if navigation_sounds:
                play_sound(r"Sounds/menu_down_up.wav")

        elif key == b'\r':
            if navigation_sounds:
                play_sound(r"Sounds/select.wav")
            return selected

        elif key in (b'\x1b', b'\x08'):
            if navigation_sounds:
                play_sound(r"Sounds/menu_back.wav")
            return None

        selected = (selected - 1) % len(items) + 1


def setup_menu_loop():
    selected = 1  # the arrow stays on the option that was just used (e.g. after toggling 7 or 8)

    while True:

        choice = menu(
            "----< Setup Menu >----",
            build_setup_options,
            start=selected
        )

        # ESC
        if choice is None:
            return
        selected = choice

        if choice == 1:
            setup_menu.pinalto_configs()
        elif choice == 2:
            setup_menu.run_winutil()
        elif choice == 3:
            setup_menu.raphi_debloat()
        elif choice == 4:
            setup_menu.create_shortcut()
            setup_menu.play_completion()
        elif choice == 5:
            if setup_menu.machine_diagnostics(version):
                setup_menu.play_completion()
        elif choice == 6:
            ani_cli.run_ani_cli()
            continue
        elif choice == 7:
            if setup_menu.toggle_autostart():
                setup_menu.play_completion()
        elif choice == 8:
            if setup_menu.toggle_stw_notifications():
                setup_menu.play_completion()
        elif choice == 9:
            if setup_menu.delete_pinaltune():
                sys.exit(0)


def customization_menu_loop():
    while True:
        choice = menu(
            "----< Dev Options >----",
            customization_options
        )

        if choice is None:
            return
        elif choice == 1:
            test_sounds_menu()
        elif choice == 2:
            change_theme_menu()
        elif choice == 3:
            copy_git_clone()
        elif choice == 4:
            stw_test_menu()
        elif choice == 5:
            if setup_menu.uninstall_fastfetch():
                setup_menu.play_completion()
        elif choice == 6:
            show_whats_new(force=True)


def copy_git_clone():
    """Copy git clone command to clipboard."""
    git_command = "git clone https://github.com/GabeSvbr/pinaltune"
    
    try:
        # Win32 clipboard (PowerShell only as winclip's own fallback)
        if not winclip.copy_text(git_command):
            raise RuntimeError("clipboard unavailable")
        clear_console()
        print(sub_header("----< Copy Git Clone >----"))
        print()
        print(f"    \033[1;92m✓ Copied to clipboard:\033[0m")
        print(f"    {git_command}")
        print()
        print("     \033[32mcontinue...\033[0m")
        msvcrt.getch()
    except Exception as e:
        clear_console()
        print(sub_header("----< Copy Git Clone >----"))
        print()
        print(f"    \033[1;31m✗ Error copying to clipboard: {e}\033[0m")
        print()
        print("     \033[32mcontinue...\033[0m")
        msvcrt.getch()


def _stw_test_screen(title):
    clear_console()
    print(sub_header(f"----< {title} >----"))
    print()


def _stw_show(title, text):
    """Shows the notification popup and tells what to expect on screen."""
    print(f"    Notification:  \033[1;92m{title}\033[0m")
    for line in text.split("\n"):
        print(f"                   \033[1;92m{line}\033[0m")
    print()
    print("    Sending it now... look at the bottom-right corner.")
    try:
        stw_notifier.show_notification(title, text)
        print("    Popup shown (6 seconds; click it to close, mouse over it to pause).")
    except Exception as e:
        print(f"    \033[1;31m✗ Could not show the popup: {e}\033[0m")


def _stw_status_lines():
    settings = stw_notifier.load_settings()
    on = "\033[1;92mON\033[0m" if settings["enabled"] else "\033[1;91mOFF\033[0m"
    tray = "\033[1;92mrunning\033[0m" if integration.is_tray_running() else "\033[1;91mnot running\033[0m"
    sound = "\033[1;92mON\033[0m" if settings["sound"] else "\033[1;91mOFF\033[0m"
    now = datetime.now()
    return [
        f"    Local time        : {theme.color(now.strftime('%H:%M:%S'))}  ({now:%Y-%m-%d})",
        f"    STW Notifications : {on}",
        f"    Tray icon         : {tray}",
        f"    Sound             : {sound}  (volume {settings['volume']}%)",
        f"    Last notified day : {settings['last_day'] or '-'} (UTC)",
        f"    Last site check   : {settings['last_check'] or '-'} (UTC)",
        f"    Last error        : {settings['last_error'] or '-'}",
        f"    Next reset        : {stw_notifier.next_reset_local():%Y-%m-%d %H:%M} (your local time)",
    ]


def _stw_status_screen():
    """STW status with a live local-time clock; any key goes back."""
    _stw_test_screen("STW status")
    while msvcrt.kbhit():
        msvcrt.getch()
    while True:
        out = "\033[H" + sub_header("----< STW status >----") + "\033[K\n\033[K\n"
        out += "".join(line + "\033[K\n" for line in _stw_status_lines())
        out += "\033[K\n     \033[32mcontinue... (any key)\033[0m\033[K"
        sys.stdout.write(out)
        sys.stdout.flush()
        for _ in range(10):  # wait up to 1s, reacting at once to a key
            if msvcrt.kbhit():
                key = msvcrt.getch()
                if key in (b"\x00", b"\xe0"):
                    msvcrt.getch()
                play_sound("Sounds/menu_back.wav")
                return
            time.sleep(0.1)


def stw_test_menu():
    while True:
        choice = menu("----< STW Notification Options >----", build_stw_options)

        if choice is None:
            return

        if choice == 1:
            _stw_test_screen("Test: with V-Bucks missions (fake data)")
            fake = [
                {"zone": "Twine Peaks", "type": "Ride the Lightning", "biome": "Forest", "power": "124", "vbucks": 50, "rewards": "V-Bucks (x50)"},
                {"zone": "Canny Valley", "type": "Fight the Storm", "biome": "Desert", "power": "64", "vbucks": 50, "rewards": "V-Bucks (x50)"},
                {"zone": "Stonewood", "type": "Retrieve the Data", "biome": "Suburbs", "power": "9", "vbucks": 0, "rewards": "Sniper Defender"},
            ]
            _stw_show(*stw_notifier.build_notification(fake))
            print()
            confirmation()

        elif choice == 2:
            _stw_test_screen("Test: no V-Bucks missions (fake data)")
            fake = [
                {"zone": "Stonewood", "type": "Retrieve the Data", "biome": "Suburbs", "power": "9", "vbucks": 0, "rewards": "Sniper Defender"},
            ]
            _stw_show(*stw_notifier.build_notification(fake))
            print()
            confirmation()

        elif choice == 3:
            _stw_test_screen("Test: real data from the site")
            print("    Reading freethevbucks.com ...")
            try:
                missions = stw_notifier.fetch_missions()
            except Exception as e:
                print(f"    \033[1;31m✗ Could not read the site: {e}\033[0m")
                print()
                confirmation()
                continue

            found = stw_notifier.vbucks_missions(missions)
            print(f"    {len(missions)} missions on the page, {len(found)} with V-Bucks:")
            for m in found:
                print(f"      - {m['zone']}: {m['type']} - {m['biome']}  (power {m['power']}, x{m['vbucks']})")
            print()
            _stw_show(*stw_notifier.build_notification(missions))
            print()
            confirmation()

        elif choice == 4:
            _stw_test_screen("Test: run the tray's daily check now")
            settings = stw_notifier.load_settings()
            if not settings["enabled"]:
                print("    \033[33m[warning]\033[0m STW Notifications is OFF - turn it ON in the Setup Menu first.")
            else:
                stw_notifier.force_recheck()
                print("    Cleared 'already notified today'.")
                if integration.is_tray_running():
                    print("    The tray icon is running: the notification should appear within ~30 seconds.")
                elif integration.launch_tray():
                    print("    The tray icon was not running; started it now. The notification should")
                    print("    appear within ~30 seconds.")
                else:
                    print("    \033[33m[warning]\033[0m could not start the tray icon (PinaltuneTray.exe not found).")
            print()
            confirmation()

        elif choice == 5:
            _stw_status_screen()

        elif choice == 6:
            _stw_test_screen("Test: stack of 5 popups")
            print("    Sending 5 popups, one every 0.4s. Only 4 fit on screen at once, so the")
            print("    oldest one closes by itself and the others move to make room.")
            print()
            for i in range(1, 6):
                try:
                    stw_notifier.show_notification(f"Stack test {i} of 5", "Daily Quests:\n(124) - Twine Peaks\n(64) - Canny Valley")
                except Exception as e:
                    print(f"    \033[1;31m✗ Could not show popup {i}: {e}\033[0m")
                    break
                time.sleep(0.4)
            print()
            confirmation()

        elif choice == 7:
            adjust_volume("Notification Volume", stw_notifier.get_volume(), stw_notifier.set_volume)
            stw_notifier.play_sound_preview()

        elif choice == 8:
            if setup_menu.toggle_stw_sound():
                setup_menu.play_completion()


def _pick_color(title, current_index, setter):
    """Color list; the highlighted line is drawn in the color it represents."""
    options = [f"{i} >> {name}" for i, (name, _) in enumerate(theme.THEMES, 1)]
    choice = silent_menu(
        f"----< {title} >----", options, navigation_sounds=True,
        start=current_index + 1, item_ansi=theme.ansi_for,
    )
    if choice is None:
        return
    setter(choice - 1)
    clear_console()
    print(sub_header(f"----< {title} >----"))
    print()
    print(f"{theme.ansi_for(choice - 1)}>> Color changed to: {theme.THEMES[choice - 1][0]}\033[0m")
    print()
    print("     \033[32mcontinue...\033[0m")
    msvcrt.getch()


def change_theme_menu():
    while True:
        options = [
            f"1 >> Primary color:   {theme.primary_name()}",
            f"2 >> Auxiliary color: {theme.accent_name()}",
        ]
        choice = silent_menu("----< Menu Colors >----", options, navigation_sounds=True)
        if choice is None:
            return
        if choice == 1:
            _pick_color("Primary Color", theme.get_primary_index(), theme.set_primary_index)
        elif choice == 2:
            _pick_color("Auxiliary Color", theme.get_accent_index(), theme.set_accent_index)


def test_sounds_menu():
    names = all_sound_files()
    options = [f"{i} >> {name}" for i, name in enumerate(names, 1)]

    while True:
        choice = silent_menu(
            "----< Test Sounds (Enter plays, Esc exits) >----",
            options
        )

        # ESC
        if choice is None:
            return

        play_sound(f"Sounds/{names[choice - 1]}")


def build_stw_helper_options():
    return [
        "1 >> Check daily missions",
        f"2 >> {setup_menu.stw_label()}",
        "3 >> Show STW Status",
        f"4 >> Notification Volume ({stw_notifier.get_volume()}%)",
        f"5 >> {setup_menu.stw_sound_label()}",
    ]


def check_daily_missions_screen():
    """Reads today's missions and shows them as a notification (popup + sound)."""
    _stw_test_screen("Daily missions")
    print("    Reading freethevbucks.com ...")
    try:
        missions = stw_notifier.fetch_missions()
    except Exception as e:
        print(f"    \033[1;31m✗ Could not read the site: {e}\033[0m")
        print()
        confirmation()
        return
    found = stw_notifier.vbucks_missions(missions)
    print(f"    {len(missions)} missions on the page, {len(found)} with V-Bucks.")
    print()
    _stw_show(*stw_notifier.build_notification(missions))
    print()
    confirmation()


def stw_helper_menu_loop():
    while True:
        choice = menu("----< STW Daily Missions Helper >----", build_stw_helper_options)

        if choice is None:
            return
        elif choice == 1:
            check_daily_missions_screen()
        elif choice == 2:
            if setup_menu.toggle_stw_notifications():
                setup_menu.play_completion()
        elif choice == 3:
            _stw_status_screen()
        elif choice == 4:
            adjust_volume("Notification Volume", stw_notifier.get_volume(), stw_notifier.set_volume)
            stw_notifier.play_sound_preview()
        elif choice == 5:
            if setup_menu.toggle_stw_sound():
                setup_menu.play_completion()


def media_menu_loop():

    while True:

        choice = menu(
            "----< Features Menu >----",
            media_options
        )

        # ESC
        if choice is None:
            return
        elif choice == 1:
            ani_cli.open_ani_cli()
        elif choice == 2:
            media_downloader.media_download()
        elif choice == 3:
            stw_helper_menu_loop()

def update():
    if not elevate.is_admin():
        # Update Windows needs Administrator (machine-wide programs): ask for it just for this
        clear_console()
        print(sub_header("----< Update Windows >----"))
        print()
        print(f"{theme.ansi()}Administrator rights are needed. Accept the Windows prompt (UAC);\033[0m")
        print(f"{theme.ansi()}the update runs in a separate Administrator window.\033[0m")
        if elevate.run_elevated("update"):
            return
        print()
        print("\033[1;93m[warning] Administrator was declined: updating without it (some programs may fail).\033[0m")
        time.sleep(1.5)

    t = time.time()
    clear_console()

    print(sub_header("----< Update Windows >----"))
    print()
    print(f"{theme.ansi()}Searching for available packages...\033[0m")
    print()

    try:
        # No stdout/stderr redirection: winget writes straight to this console,
        # so the package list, download progress and install steps show up live.
        result = subprocess.run(
            ["winget", "upgrade", "--all",
             "--accept-source-agreements",
             "--accept-package-agreements"]
        )

        print()
        bar()
        if result.returncode == 0:
            print("\033[1;92m     Update Complete\033[0m")
        else:
            print("\033[1;91m     [error] Some updates failed.\033[0m")

    except FileNotFoundError:
        print("\033[1;91m[error] winget not found.\033[0m")

    except Exception as e:
        print(f"\033[1;91m[error] update: {e}\033[0m")

    bar()
    print(f"\033[1;93m               Elapsed time: {time.time() - t:.4f}\033[0m")
    bar()
    confirmation()


def get_info():
    clear_console()
    print("Loading...")
    time.sleep(0.8)
    play_sound("Sounds\\completion.wav")
    clear_console()

    print(sub_header("----< Fastfetch >----"))
    print()

    try:
        # Finds fastfetch, or installs it (GitHub zip first, winget as a fallback)
        path = fastfetch_tool.find()
        if not path:
            path = fastfetch_tool.ensure(lambda message: print(f"\033[1;33m[info] {message}\033[0m"))
            # it was just downloaded: wipe the "installing..." messages and show only fastfetch
            clear_console()
            print(sub_header("----< Fastfetch >----"))
            print()
        print(fastfetch_tool.run(
            path,
            ["--structure-disabled", "locale:battery:terminalfont:terminal:wmtheme:wm:shell:packages:de:colors"],
        ))
    except fastfetch_tool.FastfetchError as e:
        print(f"\033[1;31m[error] {e}\033[0m")
        # fastfetch.exe could not be installed or started (it is unsigned, so Smart App Control
        # or an antivirus may block it): show the built-in machine info instead
        text = builtin_info.info_text()
        if text.strip():
            print()
            print("\033[1;33mShowing the built-in machine info instead (no fastfetch needed):\033[0m")
            print()
            print(text)

    bar()
    confirmation()

def info():
    clear_console()
    print(sub_header("----< Info >----"))
    print()
    rows = [
        ("Name", "Pinaltune - System Management Utility"),
        ("Version", version),
        ("Platform", "Windows"),
        ("Creator", "pinalto"),
        ("Repo", "https://github.com/GabeSvbr/pinaltune"),
        ("Languages", "Python, PowerShell"),
    ]
    for label, value in rows:
        print(f"    {label:<10} : {theme.color(value)}")
    print()
    confirmation()


def shutdown():
    clear_console()
    print("\033[1;38;2;255;0;0mShutting down the computer...\033[0m")
    os.system("shutdown /s /f /t 0")


def refresh_explorer():
    clear_console()
    print("Restarting Windows Explorer...")
    subprocess.run("taskkill /f /im explorer.exe", shell=True)
    subprocess.Popen("explorer.exe", shell=True)
    print("Done!")
    confirmation()


# =========================
# MAIN MENU
# =========================

set_system_volume(volume)  # applies the default volume on startup
play_sound("Sounds\\menu_in.wav")

def run_admin_task(name):
    """What the elevated copy does (see scripts/elevate.py), then it closes."""
    if name == "update":
        update()  # ends with "continue..."
    elif name == "autostart-on":
        print("Creating the Boot on startup task...")
        print("done" if integration.create_task() else "[error] could not create the task")
        time.sleep(1.2)
    elif name == "autostart-off":
        print("Removing the Boot on startup task...")
        print("done" if integration.delete_task() else "[error] could not remove the task")
        time.sleep(1.2)
    elif name == "ls":
        clear_console()
        windows_debloat.create_ls_shortcut()
        print()
        confirmation()
    else:
        print(f"\033[1;91m[error] unknown administrator task: {name}\033[0m")
        time.sleep(2)


if ADMIN_TASK:
    run_admin_task(ADMIN_TASK)
    sys.exit(0)


# =========================
# WHAT'S NEW (shown once, the first time each version is opened)
# =========================

RELEASE_NOTES = [
    "Download Web Media: one link at a time (no more lists of links or playlists)",
    "Download Web Media: files are saved straight into the output folder, no subfolders",
    "Setup Menu: the arrow stays on the option you used (Boot on startup, STW Notifications...)",
    "Tray: uses less memory while idle (the menu engine starts on the first right click)",
]


def show_whats_new(force=False):
    """Update screen. Shown once, the first time this version is opened; force=True (Dev Options)
    shows it again on demand without changing what was already seen."""
    if not force:
        try:
            if theme.get_setting("last_seen_version") == version:
                return
        except Exception:
            return

    clear_console()
    print(sub_header("----< What's New >----"))
    print()
    print(f"    {theme.color(f'Version v{version}')}")
    print()
    print(f"    {theme.accent_ansi()}Updates:\033[0m")
    print(f"        Updated to version {theme.color(version)}")
    print()
    for note in RELEASE_NOTES:
        print(f"    {theme.accent('*')} {note}")
    print()
    bar()
    print(f"    Press {theme.color('any key')} to continue...")
    while msvcrt.kbhit():
        msvcrt.getwch()
    key = msvcrt.getwch()
    if key in ("\x00", "\xe0"):
        msvcrt.getwch()
    play_sound("Sounds/menu_back.wav")

    if not force:
        try:
            theme.set_setting("last_seen_version", version)
        except Exception:
            pass


show_whats_new()


while True:

    choice = menu(
        "",
        build_options,
        header=main_header
    )

    # ESC
    if choice is None:
        break

    # Exit
    if choice == 10:
        break

    # Update Windows
    elif choice == 1:
        update()

    # Setup Options
    elif choice == 2:
        setup_menu_loop()

    # Features
    elif choice == 3:
        media_menu_loop()

    # List Machine Components
    elif choice == 4:
        get_info()

    # Refresh Windows Explorer
    elif choice == 5:
        refresh_explorer()

    # Volume
    elif choice == 6:
        adjust_volume()

    # Info
    elif choice == 7:
        info()

    # Dev Options
    elif choice == 8:
        customization_menu_loop()

    # Shutdown
    elif choice == 9:
        shutdown()



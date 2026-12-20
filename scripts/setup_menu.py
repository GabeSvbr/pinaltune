import windows_debloat, fastfetch_tool, subprocess, os, sys, time, msvcrt, winsound, theme, integration, termutil, stw_notifier, winclip
import audio
import machine_diagnostics as _diag

_BASE_DIR = getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SOUNDS_DIR = os.path.join(_BASE_DIR, "Sounds")


def clear_console():
    termutil.clear()


def bar():
    print(theme.bar_line())


def confirmation():
    input("     \033[32mcontinue...\033[0m")
    play_sound("menu_back.wav")


def play_sound(filename):
    """Play a sound file from the Sounds directory"""
    path = os.path.join(SOUNDS_DIR, filename)
    if not os.path.exists(path):
        return
    try:
        audio.play(path)
    except Exception:
        pass


def play_completion():
    play_sound("completion.wav")

def install(package_id):
    print(f"{theme.ansi()}>>  Now Installing ➜  \033[1;38;2;255;105;180m({package_id})\033[0m")
    subprocess.run([
        "winget", "install",
        "--accept-source-agreements",
        "--accept-package-agreements",
        "-e", "--id", package_id
    ])

def download_utilitaries():
    install("Python.Python.3.14"); install("Microsoft.PowerShell");  install("ImputNet.Helium");   install("Mozilla.Firefox")
    install("RARLab.WinRAR");install("VideoLAN.VLC");
    install("Klocman.BulkCrapUninstaller");install("AntibodySoftware.WizTree")
    play_completion()

def download_gaming():
    install("Valve.Steam");     install("Discord.Discord");     install("PrismLauncher.PrismLauncher")
    install("th-ch.YouTubeMusic")
    play_completion()

def download_worktools():
    install("AnyDesk.AnyDesk");     install("Microsoft.VisualStudioCode");          install("OBSProject.OBSStudio")
    install("Rufus.Rufus")
    install("TheDocumentFoundation.LibreOffice")
    play_completion()


def windows_download_all():
    download_utilitaries();     download_worktools();       download_gaming()

PINALTO_CONFIG_STEPS = [
    "Adds the 'ls' and 'ps' shortcuts that open PowerShell",
    "Aligns the taskbar icons to the left",
    "Sets the power plan to High Performance",
    "Turns on dark mode (apps and system)",
    "Resets the Start menu pins to the default layout (your current pins are lost)",
    "Hides the Widgets button and the taskbar search box",
    "Removes the startup delay of programs",
    "Adds 'End task' to the taskbar right-click menu",
    "Shows file extensions and hidden files",
    "Restarts Windows Explorer (taskbar, desktop and open folders close for a moment)",
]


def _confirm_pinalto_config():
    """Lists what Pinalto's Config does. ENTER continues, any other key goes back."""
    clear_console()
    print(theme.header("----< Pinalto's Config >----"))
    print()
    print(" This will:")
    print()
    for number, step in enumerate(PINALTO_CONFIG_STEPS, 1):
        print(f"   {number:>2}. {step}")
    print()
    print(f" Press {_GREEN}ENTER{_RESET} to continue, any other key to go back.")

    while msvcrt.kbhit():  # drop keys already waiting (a held Enter) so it can't start by accident
        msvcrt.getch()

    key = msvcrt.getch()
    if key in (b"\x00", b"\xe0"):  # arrows / function keys send a second byte; swallow it
        msvcrt.getch()
    if key == b"\r":
        return True
    play_sound("menu_back.wav")
    return False


def pinalto_configs():
    if _confirm_pinalto_config():
        windows_debloat.main_auto_install()

def copy_to_clipboard(text):
    """Copies text to the Windows clipboard with clip.exe (no PowerShell involved).
    Returns True on success."""
    if winclip.copy_text(text):  # Unicode-safe clipboard API first
        return True
    clip = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "clip.exe")
    try:
        subprocess.run(
            [clip if os.path.isfile(clip) else "clip"],
            input=text.encode("ascii"),  # both commands are plain ASCII; clip.exe reads ANSI
            check=True, capture_output=True,
        )
        return True
    except Exception:
        return False


def _copy_command(title, command):
    """Copies a PowerShell one-liner to the clipboard so it can be pasted into PowerShell."""
    clear_console()
    print(theme.header(f"----< {title} >----"))
    print()

    if copy_to_clipboard(command):
        print("\033[1;92m[ok]\033[0m Copied to clipboard:")
        print()
        print(f"    {command}")
        print()
        print(" Open PowerShell as Administrator and paste it (Ctrl+V or right-click), then Enter.")
    else:
        print("\033[31m[error] could not copy to the clipboard. Copy it manually:\033[0m")
        print()
        print(f"    {command}")
    print()
    confirmation()


def run_winutil():
    _copy_command("Chris Titus WinUtil", "irm https://christitus.com/win | iex")

def raphi_debloat():
    _copy_command("Raphi Win11Debloat", "& ([scriptblock]::Create((irm https://debloat.raphi.re/)))")


# =========================
# SHORTCUTS / START WITH WINDOWS
# =========================

def create_shortcut():
    clear_console()
    print(theme.header("----< Create Shortcuts (Desktop + Start Menu) >----"))
    print()

    try:
        for path in integration.create_shortcuts():
            print(f"\033[1;92m[ok]\033[0m {path}")
        print()
        print("\033[1;92m✓ Shortcuts created successfully!\033[0m")
        print()
        print(" To pin to the taskbar: press the Windows key, search \"Pinaltune\",")
        print(" right-click it and choose \"Pin to taskbar\".")
    except Exception as e:
        print(f"\033[31m[error] failed to create shortcuts: {e}\033[0m")


_GREEN = "\033[1;92m"
_RED = "\033[1;91m"
_RESET = "\033[0m"


def autostart_label():
    """Menu text: 'Boot on startup: ON' (ON in green) / 'Boot on startup: OFF' (OFF in red)."""
    if integration.is_autostart_enabled():
        state = f"{_GREEN}ON{_RESET}"
    else:
        state = f"{_RED}OFF{_RESET}"
    return f"Boot on startup: {state}"


def toggle_autostart():
    """Turns 'Boot on startup' on/off with no extra screen (the menu label shows the new state).
    When turned on, also starts the tray icon in the background.
    Returns True when the setting changed (the caller plays completion.wav)."""
    try:
        enabled = integration.toggle_autostart()
    except Exception as e:
        print(f"\033[31m[error] could not change the setting: {e}\033[0m")
        time.sleep(2)
        return False

    if enabled:
        try:
            integration.launch_tray()
        except Exception:
            pass
    return True


# =========================
# STW NOTIFICATIONS
# =========================

def stw_label():
    """Menu text: 'STW Notifications: ON' (green) / 'STW Notifications: OFF' (red)."""
    if stw_notifier.is_enabled():
        state = f"{_GREEN}ON{_RESET}"
    else:
        state = f"{_RED}OFF{_RESET}"
    return f"STW Notifications: {state}"


def stw_sound_label():
    """Menu text: 'Notification Sounds: ON' (green) / 'Notification Sounds: OFF' (red)."""
    if stw_notifier.is_sound_enabled():
        state = f"{_GREEN}ON{_RESET}"
    else:
        state = f"{_RED}OFF{_RESET}"
    return f"Notification Sounds: {state}"


def toggle_stw_sound():
    """Turns the notification sound on/off (the menu label shows the new state).
    Returns True when the setting changed (the caller plays completion.wav)."""
    try:
        stw_notifier.set_sound_enabled(not stw_notifier.is_sound_enabled())
    except Exception as e:
        print(f"\033[31m[error] could not change the setting: {e}\033[0m")
        time.sleep(2)
        return False
    return True


def toggle_stw_notifications():
    """Turns the daily Save the World V-Bucks notification on/off with no extra screen
    (the menu label shows the new state). The check runs inside the tray icon, so when
    turned on the tray is started in the background if it is not running.
    Returns True when the setting changed (the caller plays completion.wav)."""
    try:
        enabled = stw_notifier.set_enabled(not stw_notifier.is_enabled())
    except Exception as e:
        print(f"\033[31m[error] could not change the setting: {e}\033[0m")
        time.sleep(2)
        return False

    if enabled:
        try:
            if not integration.is_tray_running():
                integration.launch_tray()
        except Exception:
            pass
    return True


# =========================
# MACHINE DIAGNOSTICS
# =========================

def machine_diagnostics(version):
    """Checks the PC, runs fastfetch in the background and copies the report to the
    clipboard (Ctrl+V). Returns True when the report was copied."""
    clear_console()
    print(theme.header("----< Machine Diagnostics >----"))
    print()

    colors = {"OK": _GREEN, "WARN": "\033[1;93m", "INFO": "\033[1;96m"}

    def log(message):
        print(f" \033[33m*\033[0m {message}")

    def show(check):
        first, *rest = check.detail.split("\n")
        print(f"  {colors.get(check.status, '')}[{check.status:<4}]{_RESET} {check.label}: {first}")
        for line in rest:
            print(f"           {line}")

    result = _diag.run(log, show)
    print()

    if result["fastfetch_error"]:
        print(f"\033[1;33m[fastfetch]\033[0m {result['fastfetch_error']}")
        if result["builtin"]:
            print("            Using the built-in machine info instead (no fastfetch needed).")
        print()
    if result["system_text"].strip():
        bar()
        print(result["system_text"].strip())
        bar()
        print()

    report = _diag.build_report(
        version, result["system_text"], result["checks"], result["fastfetch_error"], result["builtin"]
    )
    copied = winclip.copy_text(report)
    if copied:
        print(f"\033[1;92m[ok]\033[0m Report copied - paste it anywhere with Ctrl+V.")
    else:
        print("\033[31m[error] could not copy to the clipboard.\033[0m")
    print()
    confirmation()
    return copied


# =========================
# UNINSTALL FASTFETCH
# =========================

def uninstall_fastfetch():
    """Uninstalls fastfetch via winget (and Pinaltune's own portable copy). Returns True on success."""
    clear_console()
    print(theme.header("----< Uninstall fastfetch (winget) >----"))
    print()

    if not fastfetch_tool.find():
        print("\033[1;93m[info]\033[0m fastfetch is not installed - nothing to remove.")
        print()
        confirmation()
        return False

    answer = input(f"     Uninstall fastfetch? ({_GREEN}y{_RESET}/n): ").strip().lower()
    print()
    if answer not in ("y", "yes", "s", "sim"):
        print("\033[1;92m[ok]\033[0m Cancelled - nothing was removed.")
        time.sleep(1.2)
        return False

    try:
        fastfetch_tool.uninstall(lambda message: print(f" \033[33m*\033[0m {message}"))
    except fastfetch_tool.FastfetchError as e:
        print(f"\033[31m[error] {e}\033[0m")
        print()
        confirmation()
        return False

    print("\033[1;92m[ok]\033[0m fastfetch was uninstalled.")
    print()
    confirmation()
    return True


# =========================
# DELETE PINALTUNE
# =========================

def _confirm_delete_word(word):
    """Reads the confirmation key by key. Each key must be the next letter of `word`;
    ANY other key (ESC, ENTER too early, a wrong letter, backspace...) cancels at once,
    without needing ENTER. After the last letter, ENTER confirms and any other key cancels.
    Returns True only when `word` was typed completely and confirmed."""
    while msvcrt.kbhit():  # ignore keys pressed before the prompt appeared
        msvcrt.getwch()
    print(f"     {_RED}Type {word} to confirm{_RESET} (any other key cancels): ", end="", flush=True)
    typed = ""
    while True:
        ch = msvcrt.getwch()
        if ch in ("\x00", "\xe0"):  # arrow / function key: swallow its second code, then cancel
            msvcrt.getwch()
            return False
        if len(typed) < len(word):
            if ch != word[len(typed)]:
                return False
            typed += ch
            print(ch, end="", flush=True)
        else:
            return ch == "\r"


def delete_pinaltune():
    """Removes Pinaltune from the machine. Returns True when it was removed
    (the caller must close the program), False when cancelled."""
    dirs, files = integration.removal_targets()

    clear_console()
    print(theme.header("----< Delete Pinaltune >----", _RED))
    print()
    print(" This will permanently remove:")
    print("   - Boot on startup entry + tray icon")
    print("   - Desktop and Start Menu shortcuts")
    print(f"   - the '{integration.CLI_NAME}' terminal command")
    for path in dirs:
        print(f"   - {path}")
    for path in files:
        print(f"   - {path}")
    print()
    print(" NOT removed: your Downloads\\output folder, programs installed through")
    print(" winget, and ani-cli files (use its own uninstall). If Pinaltune is pinned")
    print(" to the taskbar, unpin it manually (right-click > Unpin).")
    if not integration.is_frozen():
        print(" Running from source: the source-code folder is NOT touched.")
    print()

    if not _confirm_delete_word("DELETE"):
        print()
        print()
        print("\033[1;92m[ok]\033[0m Cancelled - nothing was removed.")
        print()
        confirmation()
        return False

    print()

    def step(label, action):
        try:
            result = action()
            print(f"\033[1;92m[ok]\033[0m {label}")
            return result
        except Exception as e:
            print(f"\033[33m[warning]\033[0m {label}: {e}")

    step("tray icon closed", integration.stop_tray)
    step("boot on startup removed", integration.disable_autostart)
    step("shortcuts removed", integration.remove_shortcuts)
    step(f"'{integration.CLI_NAME}' command removed", integration.remove_cli_command)

    try:
        integration.schedule_removal(dirs, files)
        print("\033[1;92m[ok]\033[0m program files scheduled for removal (they go away as soon as this window closes)")
    except Exception as e:
        print(f"\033[31m[error] could not schedule file removal: {e}\033[0m")
        print(" Delete these manually: " + ", ".join(dirs + files))
        print()
        confirmation()
        return False

    print()
    print("\033[1;92mPinaltune was removed. Closing...\033[0m")
    play_completion()
    time.sleep(2)
    return True

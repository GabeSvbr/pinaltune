"""
Standalone script to create the Pinaltune shortcuts (Desktop + Start Menu)
WITHOUT running the main application.

The Start Menu shortcut is the one you can right-click > "Pin to taskbar".
"""

import os
import sys
import time
import ctypes

version = "2.6"

_BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_BASE_DIR, "scripts"))

import integration


def clear_console():
    os.system("cls" if os.name == "nt" else "clear")


def bar():
    print("\033[1;38;2;124;77;255m" + "-" * 120 + "\033[0m")


def create_shortcut():
    """Create the Desktop and Start Menu shortcuts for Pinaltune"""
    clear_console()
    bar()
    print(f"\033[1;38;2;124;77;255m --> Create Shortcuts (Pinaltune v{version})\033[0m")
    bar()
    print()

    try:
        paths = integration.create_shortcuts()
    except Exception as e:
        print("\033[31m[error] failed to create shortcuts:\033[0m")
        print(f"    {e}")
        print()
        return False

    for path in paths:
        print(f"\033[1;92m[ok]\033[0m {path}")
    print()
    print("\033[1;92m✓ Shortcuts created successfully!\033[0m")
    return True


if __name__ == "__main__":
    create_shortcut()
    print()
    time.sleep(2)

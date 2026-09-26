import argparse
from pathlib import Path
import sys

from .storage import Store, default_data_dir


def main():
    parser = argparse.ArgumentParser(description="Frontina local desktop receptionist")
    parser.add_argument("--db", type=Path, help="SQLite database path (default: OS application-data folder)")
    parser.add_argument("--check", action="store_true", help="Check imports and timezone support without creating data or launching a window")
    args = parser.parse_args()
    if args.check:
        from zoneinfo import ZoneInfo
        import sqlite3
        import tkinter
        ZoneInfo("Europe/Skopje")
        print("Python %s | SQLite %s | Tk %s | timezone data available" %
              (sys.version.split()[0], sqlite3.sqlite_version, tkinter.TkVersion))
        if tkinter.TkVersion < 8.6:
            print("Use a current python.org Python with Tk 8.6+ for the desktop UI; this system Tk is outdated.")
        return
    from .desktop import run
    import tkinter
    if tkinter.TkVersion < 8.6:
        parser.error("The desktop needs Tk 8.6+. Install a current Python from python.org; macOS system Python includes outdated Tk.")
    run(Store(args.db or default_data_dir() / "frontina.sqlite3"))


if __name__ == "__main__":
    main()

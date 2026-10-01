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
        from PySide6 import __version__ as pyside_version
        from PySide6.QtCore import qVersion
        ZoneInfo("Europe/Skopje")
        print("Python %s | SQLite %s | PySide6 %s | Qt %s | timezone data available" %
              (sys.version.split()[0], sqlite3.sqlite_version, pyside_version, qVersion()))
        return
    from .desktop import run
    run(Store(args.db or default_data_dir() / "frontina.sqlite3"))


if __name__ == "__main__":
    main()

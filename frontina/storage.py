import json
import os
from pathlib import Path
import secrets
import sqlite3
import sys
from contextlib import contextmanager


def default_data_dir():
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Frontina"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Frontina"
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "frontina"


SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS resources (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, kind TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS services (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE,
    duration INTEGER NOT NULL CHECK(duration > 0),
    requirements TEXT NOT NULL, approval_required INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS bookings (
    id TEXT PRIMARY KEY, request_id TEXT NOT NULL UNIQUE,
    service_id INTEGER NOT NULL REFERENCES services(id),
    customer TEXT NOT NULL, phone TEXT NOT NULL, start INTEGER NOT NULL,
    end INTEGER NOT NULL, quantity INTEGER NOT NULL CHECK(quantity > 0),
    status TEXT NOT NULL CHECK(status IN ('pending', 'confirmed', 'cancelled')),
    source TEXT NOT NULL DEFAULT 'unknown' CHECK(source IN ('manual', 'sms', 'unknown')),
    CHECK(end > start)
);
CREATE INDEX IF NOT EXISTS bookings_time ON bookings(start, end);
CREATE TABLE IF NOT EXISTS allocations (
    booking_id TEXT NOT NULL REFERENCES bookings(id),
    resource_id INTEGER NOT NULL REFERENCES resources(id),
    PRIMARY KEY(booking_id, resource_id)
);
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY, channel TEXT NOT NULL, phone TEXT NOT NULL,
    role TEXT NOT NULL, body TEXT NOT NULL, created INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS proposals (
    channel TEXT NOT NULL, phone TEXT NOT NULL, payload TEXT NOT NULL,
    expires INTEGER NOT NULL, PRIMARY KEY(channel, phone)
);
CREATE TABLE IF NOT EXISTS events (
    id TEXT PRIMARY KEY, payload TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'queued',
    created INTEGER NOT NULL, error TEXT
);
CREATE TABLE IF NOT EXISTS outbox (
    id TEXT PRIMARY KEY, phone TEXT NOT NULL, body TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued', created INTEGER NOT NULL,
    expires INTEGER NOT NULL, detail TEXT NOT NULL DEFAULT ''
);
PRAGMA user_version = 2;
"""


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version > 2:
                raise RuntimeError("This database was created by a newer Frontina version.")
            db.execute("PRAGMA journal_mode = WAL")
            db.executescript(SCHEMA)
            booking_columns = {row[1] for row in db.execute("PRAGMA table_info(bookings)")}
            if "source" not in booking_columns:
                db.execute("ALTER TABLE bookings ADD COLUMN source TEXT NOT NULL DEFAULT 'unknown'")
            db.execute("PRAGMA user_version = 2")
            db.execute("INSERT OR IGNORE INTO settings VALUES (?, ?)",
                       ("bridge_token", json.dumps(secrets.token_urlsafe(32))))
        if os.name != "nt":
            self.path.chmod(0o600)

    @contextmanager
    def connect(self, write=False):
        db = sqlite3.connect(str(self.path), timeout=15)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        try:
            if write:
                db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def get(self, key, default=None):
        with self.connect() as db:
            row = db.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
            return json.loads(row[0]) if row else default

    def set(self, key, value):
        with self.connect(write=True) as db:
            db.execute("INSERT INTO settings VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                       (key, json.dumps(value)))

    def rows(self, sql, args=()):
        with self.connect() as db:
            return [dict(row) for row in db.execute(sql, args)]

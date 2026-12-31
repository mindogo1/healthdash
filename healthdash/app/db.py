"""SQLite storage. One file in /data, which Home Assistant includes in backups."""
import json
import os
import secrets
import sqlite3
import time
from contextlib import contextmanager

DB_PATH = os.environ.get("HEALTHDASH_DB", "/data/healthdash.db")

# Append new steps to the end; never edit a step that has shipped.
MIGRATIONS = [
    """
    CREATE TABLE users (
        id INTEGER PRIMARY KEY,
        ha_id TEXT NOT NULL UNIQUE,
        name TEXT NOT NULL,
        token TEXT NOT NULL UNIQUE,
        created REAL NOT NULL
    );
    CREATE TABLE settings (
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        key TEXT NOT NULL,
        value TEXT NOT NULL,
        PRIMARY KEY (user_id, key)
    );
    CREATE TABLE activities (
        id INTEGER PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        source TEXT NOT NULL,            -- manual | hevy | hc
        ext_id TEXT NOT NULL,
        type TEXT NOT NULL,
        title TEXT NOT NULL DEFAULT '',
        start_ts REAL NOT NULL,
        day TEXT NOT NULL,
        duration_s REAL NOT NULL DEFAULT 0,
        distance_m REAL, calories REAL, steps INTEGER,
        avg_hr REAL, max_hr REAL,
        notes TEXT NOT NULL DEFAULT '',
        dup_of INTEGER,                  -- same session recorded by a better source
        hidden INTEGER NOT NULL DEFAULT 0,
        UNIQUE (user_id, source, ext_id)
    );
    CREATE INDEX activities_day ON activities (user_id, day);
    CREATE TABLE sets (
        activity_id INTEGER NOT NULL REFERENCES activities(id) ON DELETE CASCADE,
        ex_idx INTEGER NOT NULL,
        set_idx INTEGER NOT NULL,
        exercise TEXT NOT NULL,
        template_id TEXT,
        kind TEXT NOT NULL DEFAULT 'normal',
        weight_kg REAL, reps REAL, distance_m REAL, duration_s REAL, rpe REAL,
        PRIMARY KEY (activity_id, ex_idx, set_idx)
    );
    CREATE TABLE exercise_templates (
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        id TEXT NOT NULL, title TEXT NOT NULL, muscle TEXT NOT NULL,
        PRIMARY KEY (user_id, id)
    );
    CREATE TABLE samples (
        id INTEGER PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        type TEXT NOT NULL,
        key TEXT NOT NULL,               -- identity for upserts
        ext_id TEXT NOT NULL DEFAULT '', -- Health Connect record id, for deletions
        origin TEXT NOT NULL,            -- app that measured it
        ts REAL NOT NULL,
        day TEXT NOT NULL,
        value REAL NOT NULL,
        lo REAL, hi REAL,
        UNIQUE (user_id, type, key)
    );
    CREATE INDEX samples_day ON samples (user_id, type, day, origin, value);
    CREATE INDEX samples_ext ON samples (user_id, ext_id) WHERE ext_id != '';
    CREATE TABLE sleep (
        id INTEGER PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        ext_id TEXT NOT NULL,
        source TEXT NOT NULL,
        day TEXT NOT NULL,               -- the morning you woke up
        start_ts REAL NOT NULL, end_ts REAL NOT NULL,
        deep_s REAL, rem_s REAL, light_s REAL, awake_s REAL,
        UNIQUE (user_id, ext_id)
    );
    CREATE INDEX sleep_day ON sleep (user_id, day);
    CREATE TABLE water (
        id INTEGER PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        ext_id TEXT NOT NULL, source TEXT NOT NULL,
        day TEXT NOT NULL, ts REAL NOT NULL, ml REAL NOT NULL,
        UNIQUE (user_id, ext_id)
    );
    CREATE INDEX water_day ON water (user_id, day);
    CREATE TABLE food (
        id INTEGER PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        ext_id TEXT NOT NULL, source TEXT NOT NULL,
        day TEXT NOT NULL, ts REAL NOT NULL,
        meal TEXT NOT NULL DEFAULT 'snack',
        name TEXT NOT NULL DEFAULT '',
        kcal REAL NOT NULL DEFAULT 0,
        protein REAL, carbs REAL, fat REAL,
        UNIQUE (user_id, ext_id)
    );
    CREATE INDEX food_day ON food (user_id, day);
    CREATE TABLE habits (
        id INTEGER PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        name TEXT NOT NULL,
        icon TEXT NOT NULL DEFAULT '',
        kind TEXT NOT NULL,              -- check | count | auto
        metric TEXT,                     -- for auto
        at_most INTEGER NOT NULL DEFAULT 0,
        target REAL NOT NULL DEFAULT 1,
        unit TEXT NOT NULL DEFAULT '',
        weekdays INTEGER NOT NULL DEFAULT 127,  -- bit 0 = Monday
        per_week INTEGER,                -- if set: N times a week, any day
        sort INTEGER NOT NULL DEFAULT 0,
        archived INTEGER NOT NULL DEFAULT 0,
        created_day TEXT NOT NULL
    );
    CREATE TABLE habit_logs (
        habit_id INTEGER NOT NULL REFERENCES habits(id) ON DELETE CASCADE,
        day TEXT NOT NULL,
        value REAL NOT NULL,
        PRIMARY KEY (habit_id, day)
    );
    """,
    # Accounts of our own. ha_id stays NOT NULL ("local:..." without Home Assistant): rebuilding the users table
    # would cascade into everybody's data.
    """
    ALTER TABLE users ADD COLUMN login TEXT;
    ALTER TABLE users ADD COLUMN password TEXT;
    ALTER TABLE users ADD COLUMN is_admin INTEGER NOT NULL DEFAULT 0;
    CREATE UNIQUE INDEX users_login ON users (login COLLATE NOCASE);
    UPDATE users SET is_admin=1 WHERE id=(SELECT MIN(id) FROM users);
    CREATE TABLE sessions (
        hash TEXT PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        ha_id TEXT,
        seen REAL NOT NULL
    );
    CREATE INDEX sessions_user ON sessions (user_id);
    """,
    # A paired phone is a session with a name. It sends its token itself instead of in a cookie.
    # edited: when a value was last changed, so that of two changes made apart from each other the newest stays.
    """
    ALTER TABLE sessions ADD COLUMN device TEXT;
    ALTER TABLE water ADD COLUMN edited REAL NOT NULL DEFAULT 0;
    ALTER TABLE activities ADD COLUMN edited REAL NOT NULL DEFAULT 0;
    ALTER TABLE habit_logs ADD COLUMN edited REAL NOT NULL DEFAULT 0;
    """,
    # The heart rate of one night, for estimating the resting heart rate.
    """
    CREATE INDEX samples_heart ON samples (user_id, ts, value) WHERE type='heart_rate';
    """,
    """
    ALTER TABLE habits ADD COLUMN remind TEXT;  -- json, see reminder() in web.py
    """,
    # Automatic habits: 1 for a day marked as done by hand, whatever the health data says.
    """
    ALTER TABLE habit_logs ADD COLUMN hand INTEGER NOT NULL DEFAULT 0;
    """,
    # Days on which the streak of a habit is protected. Only stats.PASSES a month count.
    """
    CREATE TABLE habit_passes (
        habit_id INTEGER NOT NULL REFERENCES habits(id) ON DELETE CASCADE,
        day TEXT NOT NULL,
        active INTEGER NOT NULL,
        edited REAL NOT NULL,
        PRIMARY KEY (habit_id, day)
    );
    """,
]

DEFAULTS = {
    "goals": {"steps": 8000, "active_min": 30, "sleep_h": 8, "water_ml": 2500,
              "kcal": 2200, "protein": 120, "carbs": None, "fat": None, "weight": None},
    "modules": {"water": True, "food": True, "sleep": True, "body": True},
    "ha_map": {},
    "weight_tolerance": 5,
    "lan_url": "",
}


def connect():
    con = sqlite3.connect(DB_PATH, timeout=30, isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    con.execute("PRAGMA synchronous=NORMAL")
    return con


@contextmanager
def tx():
    """A connection with an open write transaction; commits unless an error escapes."""
    con = connect()
    try:
        con.execute("BEGIN IMMEDIATE")
        yield con
        con.execute("COMMIT")
    except BaseException:
        if con.in_transaction:
            con.execute("ROLLBACK")
        raise
    finally:
        con.close()


@contextmanager
def ro():
    con = connect()
    try:
        yield con
    finally:
        con.close()


def migrate():
    with ro() as con:
        con.execute("PRAGMA journal_mode=WAL")
        version = con.execute("PRAGMA user_version").fetchone()[0]
        for i, step in enumerate(MIGRATIONS[version:], start=version + 1):
            con.executescript(f"BEGIN;{step};PRAGMA user_version={i};COMMIT;")


def get_setting(con, uid, key, default=None):
    row = con.execute("SELECT value FROM settings WHERE user_id=? AND key=?", (uid, key)).fetchone()
    fallback = DEFAULTS.get(key, default)
    if not row:
        return dict(fallback) if isinstance(fallback, dict) else fallback
    value = json.loads(row["value"])
    if isinstance(fallback, dict) and isinstance(value, dict):
        return {**fallback, **value}
    return value


def set_setting(con, uid, key, value):
    con.execute("INSERT INTO settings VALUES (?,?,?) ON CONFLICT DO UPDATE SET value=excluded.value",
                (uid, key, json.dumps(value)))


def ensure_user(ha_id, name):
    """The account behind a Home Assistant login, created on the first visit."""
    with ro() as con:
        row = con.execute("SELECT * FROM users WHERE ha_id=?", (ha_id,)).fetchone()
        if row and (row["name"] == name or not name):
            return dict(row)
    with tx() as con:
        con.execute("INSERT INTO users (ha_id,name,token,created,is_admin) "
                    "SELECT ?,?,?,?,NOT EXISTS (SELECT 1 FROM users) WHERE true "
                    "ON CONFLICT(ha_id) DO UPDATE SET name=excluded.name",
                    (ha_id, name or "Me", secrets.token_urlsafe(24), time.time()))
        return dict(con.execute("SELECT * FROM users WHERE ha_id=?", (ha_id,)).fetchone())

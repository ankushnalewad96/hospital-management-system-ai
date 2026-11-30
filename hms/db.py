"""SQLite access layer (stdlib only, no ORM)."""
import sqlite3
import uuid
from pathlib import Path

from flask import current_app, g

SCHEMA_PATH = Path(__file__).with_name("schema.sql")


def _connect(app):
    uri = app.config["_DB_URI"]
    conn = sqlite3.connect(uri, uri=True, detect_types=sqlite3.PARSE_DECLTYPES, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def configure(app):
    db = app.config["DATABASE"]
    if db == ":memory:":
        # Shared in-memory DB so every request sees the same data; a keeper connection keeps it alive.
        app.config["_DB_URI"] = f"file:hms-{uuid.uuid4().hex}?mode=memory&cache=shared"
        app.extensions["hms_db_keeper"] = _connect(app)
    else:
        Path(db).parent.mkdir(parents=True, exist_ok=True)
        app.config["_DB_URI"] = f"file:{db}"
    app.teardown_appcontext(close_db)


def get_db():
    if "db" not in g:
        g.db = _connect(current_app)
    return g.db


def close_db(_exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = get_db()
    db.executescript(SCHEMA_PATH.read_text())
    db.commit()


def query(sql, args=(), one=False):
    cur = get_db().execute(sql, args)
    rows = cur.fetchall()
    cur.close()
    if one:
        return dict(rows[0]) if rows else None
    return [dict(r) for r in rows]


def execute(sql, args=(), commit=True):
    db = get_db()
    cur = db.execute(sql, args)
    if commit:
        db.commit()
    return cur.lastrowid


def insert(table, data, commit=True):
    cols = ", ".join(data.keys())
    marks = ", ".join("?" for _ in data)
    return execute(f"INSERT INTO {table} ({cols}) VALUES ({marks})", tuple(data.values()), commit)


def update(table, row_id, data, commit=True):
    if not data:
        return
    sets = ", ".join(f"{k} = ?" for k in data)
    execute(f"UPDATE {table} SET {sets} WHERE id = ?", (*data.values(), row_id), commit)

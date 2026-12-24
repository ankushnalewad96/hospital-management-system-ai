"""Database access layer for SQLite (development) and PostgreSQL (production).

Application SQL is written once in a small portable dialect (SQLite style:
``?`` placeholders, ``datetime('now')``) and translated for PostgreSQL here,
so business code never branches on the database.

Select the database with ``HMS_DATABASE_URL``:
    sqlite:///path/to/hms.sqlite3   (default: instance/hms.sqlite3)
    postgresql://user:pass@host:5432/hms
"""
import re
import sqlite3
import uuid
from pathlib import Path

from flask import current_app, g

from .migrations import MIGRATIONS

SCHEMA_PATH = Path(__file__).with_name("schema.sql")


# --------------------------------------------------------------------------- dialects
def _replace_outside_quotes(sql, fn):
    """Apply fn to the parts of sql that are not inside single-quoted literals."""
    parts = re.split(r"('(?:[^']|'')*')", sql)
    return "".join(p if i % 2 else fn(p) for i, p in enumerate(parts))


_PG_TS = "to_char(timezone('UTC', now()){mod}, '{fmt}')"


def _pg_datetime(m):
    func, mod = m.group(1).lower(), m.group(2)
    fmt = "YYYY-MM-DD HH24:MI:SS" if func == "datetime" else "YYYY-MM-DD"
    return _PG_TS.format(mod=f" + interval '{mod}'" if mod else "", fmt=fmt)


_DT_RE = re.compile(r"\b(datetime|date)\(\s*'now'\s*(?:,\s*'([+-]?\d+ (?:days?|hours?|minutes?))'\s*)?\)", re.I)


def to_postgres(sql):
    """Translate the portable SQL dialect to PostgreSQL."""
    sql = _DT_RE.sub(_pg_datetime, sql)  # literals inside datetime() are part of the match

    def fix(chunk):
        chunk = chunk.replace("?", "%s")
        chunk = re.sub(r"\bINTEGER PRIMARY KEY AUTOINCREMENT\b", "SERIAL PRIMARY KEY", chunk, flags=re.I)
        chunk = re.sub(r"\bREAL\b", "DOUBLE PRECISION", chunk)
        chunk = re.sub(r"\bLIKE\b", "ILIKE", chunk)  # SQLite LIKE is case-insensitive
        return chunk
    return _replace_outside_quotes(sql, fix)


class Dialect:
    name = "sqlite"

    def sql(self, s):
        return s

    def insert_sql(self, s):
        return s


class PostgresDialect(Dialect):
    name = "postgresql"

    def sql(self, s):
        return to_postgres(s)

    def insert_sql(self, s):
        return to_postgres(s) + " RETURNING id"


# --------------------------------------------------------------------------- connections
def _sqlite_connect(app):
    conn = sqlite3.connect(app.config["_DB_URI"], uri=True, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn


def _pg_connect(app):
    connect = app.config.get("PG_CONNECT")
    if connect is None:
        try:
            import psycopg
            from psycopg.rows import dict_row
        except ImportError as e:  # pragma: no cover - depends on deployment
            raise RuntimeError("PostgreSQL selected but psycopg is not installed: pip install 'psycopg[binary]'") from e

        def connect(url):
            return psycopg.connect(url, row_factory=dict_row)
    return connect(app.config["_DB_URI"])


def configure(app):
    url = app.config.get("DATABASE_URL") or ""
    if url.startswith(("postgres://", "postgresql://")):
        app.config["_DB_URI"] = url
        app.extensions["hms_dialect"] = PostgresDialect()
        app.extensions["hms_connect"] = _pg_connect
    else:
        path = url[len("sqlite:///"):] if url.startswith("sqlite:///") else app.config["DATABASE"]
        if path == ":memory:":
            # Shared in-memory DB so every request sees the same data; a keeper connection keeps it alive.
            app.config["_DB_URI"] = f"file:hms-{uuid.uuid4().hex}?mode=memory&cache=shared"
            app.extensions["hms_db_keeper"] = _sqlite_connect(app)
        else:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            app.config["_DB_URI"] = f"file:{path}"
        app.extensions["hms_dialect"] = Dialect()
        app.extensions["hms_connect"] = _sqlite_connect
    app.teardown_appcontext(close_db)


def dialect():
    return current_app.extensions["hms_dialect"]


def get_db():
    if "db" not in g:
        g.db = current_app.extensions["hms_connect"](current_app)
    return g.db


def close_db(_exc=None):
    conn = g.pop("db", None)
    if conn is not None:
        try:
            conn.rollback()  # never leave a half-finished transaction behind
        except Exception:
            pass
        conn.close()


def commit():
    get_db().commit()


# --------------------------------------------------------------------------- queries
def _row(r):
    return dict(r) if r is not None else None


def query(sql, args=(), one=False):
    cur = get_db().execute(dialect().sql(sql), tuple(args))
    rows = cur.fetchall()
    if one:
        return _row(rows[0]) if rows else None
    return [_row(r) for r in rows]


def execute(sql, args=(), commit=True):
    conn = get_db()
    conn.execute(dialect().sql(sql), tuple(args))
    if commit:
        conn.commit()


def insert(table, data, commit=True, returning_id=True):
    """Insert a row; returns its id (pass returning_id=False for tables without an `id` column)."""
    cols = ", ".join(data.keys())
    marks = ", ".join("?" for _ in data)
    sql = f"INSERT INTO {table} ({cols}) VALUES ({marks})"
    conn = get_db()
    cur = conn.execute((dialect().insert_sql if returning_id else dialect().sql)(sql), tuple(data.values()))
    if not returning_id:
        new_id = None
    elif dialect().name == "postgresql":
        row = cur.fetchone()
        new_id = row["id"] if isinstance(row, dict) else row[0]
    else:
        new_id = cur.lastrowid
    if commit:
        conn.commit()
    return new_id


def update(table, row_id, data, commit=True):
    if not data:
        return
    sets = ", ".join(f"{k} = ?" for k in data)
    execute(f"UPDATE {table} SET {sets} WHERE id = ?", (*data.values(), row_id), commit)


# --------------------------------------------------------------------------- schema & migrations
def _split_statements(script):
    """Split a migration script into statements (drops full-line -- comments)."""
    body = "\n".join(line for line in script.splitlines() if not line.lstrip().startswith("--"))
    return [s.strip() for s in body.split(";") if s.strip()]


def _run_script(script):
    conn = get_db()
    for stmt in _split_statements(script):
        conn.execute(dialect().sql(stmt))


def schema_version():
    conn = get_db()
    conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY, name TEXT NOT NULL, "
                 "applied_at TEXT NOT NULL)")
    conn.commit()
    row = query("SELECT MAX(version) AS v FROM schema_migrations", one=True)
    return row["v"] or 0


def migrate():
    """Apply the base schema and every pending migration, each in its own transaction."""
    current = schema_version()
    applied = []
    steps = [(1, "base schema", SCHEMA_PATH.read_text())] + list(MIGRATIONS)
    for version, name, script in steps:
        if version <= current:
            continue
        try:
            if isinstance(script, dict):
                # Database-specific part first (e.g. SQLite table rebuilds), then the shared part
                _run_script(script.get(dialect().name, ""))
                _run_script(script.get("common", ""))
            else:
                _run_script(script)
            execute("INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, datetime('now'))",
                    (version, name), commit=False)
            get_db().commit()
            applied.append(version)
        except Exception:
            get_db().rollback()
            raise
        finally:
            if dialect().name == "sqlite":
                get_db().execute("PRAGMA foreign_keys = ON")  # a table rebuild may have switched it off
    return applied


def latest_version():
    return max([1] + [m[0] for m in MIGRATIONS])


def init_db():
    return migrate()

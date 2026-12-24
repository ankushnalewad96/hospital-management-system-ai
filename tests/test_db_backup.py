import sqlite3

import pytest

from hms import backup, create_app, db
from hms.config import TestConfig
from hms.db import to_postgres

from .conftest import PG_URL


def test_postgres_translation():
    sql = ("SELECT * FROM t WHERE a = ? AND name LIKE ? AND ts >= datetime('now', '-30 days') "
           "AND d <= date('now','+60 days') AND note = 'what? LIKE it'")
    out = to_postgres(sql)
    assert out.count("%s") == 2 and "ILIKE" in out
    assert "interval '-30 days'" in out and "interval '+60 days'" in out and "datetime(" not in out
    assert "'what? LIKE it'" in out  # string literals untouched
    ddl = to_postgres("CREATE TABLE x (id INTEGER PRIMARY KEY AUTOINCREMENT, price REAL, ts TEXT DEFAULT (datetime('now')))")
    assert "SERIAL PRIMARY KEY" in ddl and "DOUBLE PRECISION" in ddl and "to_char(" in ddl


def test_migrations_recorded_and_idempotent(app):
    with app.app_context():
        versions = [r["version"] for r in db.query("SELECT version FROM schema_migrations ORDER BY version")]
        assert versions == list(range(1, db.latest_version() + 1))
        assert db.migrate() == []


@pytest.mark.skipif(bool(PG_URL), reason="SQLite file upgrade path")
def test_upgrades_existing_v1_database(tmp_path):
    path = tmp_path / "old.sqlite3"
    conn = sqlite3.connect(path)
    conn.executescript(open(db.SCHEMA_PATH).read())
    conn.execute("CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT NOT NULL)")
    conn.execute("INSERT INTO schema_migrations VALUES (1, 'base schema', '2026-11-30')")
    conn.execute("INSERT INTO departments (code, name_en, name_ar) VALUES ('IM','Internal','باطنية')")
    conn.commit()
    conn.close()
    app = create_app(TestConfig, DATABASE=str(path), SEED_DEMO_DATA=False)
    with app.app_context():
        assert db.schema_version() == db.latest_version()
        assert db.query("SELECT code FROM departments", one=True)["code"] == "IM"  # data kept
        cols = [r["name"] for r in db.query("PRAGMA table_info(users)")]
        assert "mfa_enabled" in cols and "locked_until" in cols
        pcols = [r["name"] for r in db.query("PRAGMA table_info(patients)")]
        assert "abha_number" in pcols and "aadhaar_last4" in pcols


@pytest.fixture
def file_app(tmp_path):
    if PG_URL:
        pytest.skip("file-based SQLite backup test")
    return create_app(TestConfig, DATABASE=str(tmp_path / "hms.sqlite3"), BACKUP_DIR=str(tmp_path / "bk"),
                      BACKUP_KEY=backup.new_key())


def test_encrypted_backup_verify_restore(file_app, tmp_path):
    cfg = file_app.config
    res = backup.create_backup(cfg, require_key=True)
    data = open(res["file"], "rb").read()
    assert res["encrypted"] and res["file"].endswith(".sqlite3.enc")
    assert b"Mohammed" not in data and b"SQLite format" not in data  # nothing readable without the key
    v = backup.verify_backup(res["file"], cfg["BACKUP_KEY"])
    assert v["ok"] and v["schema_version"] == db.latest_version() and v["rows"]["patients"] == 5
    with pytest.raises(RuntimeError, match="Wrong backup key"):
        backup.verify_backup(res["file"], backup.new_key())
    target = tmp_path / "restored.sqlite3"
    backup.restore_backup(res["file"], cfg["BACKUP_KEY"], str(target))
    assert sqlite3.connect(target).execute("SELECT COUNT(*) FROM patients").fetchone()[0] == 5
    with pytest.raises(RuntimeError, match="exists"):
        backup.restore_backup(res["file"], cfg["BACKUP_KEY"], str(target))
    # tampering is detected by the checksum
    with open(res["file"], "ab") as f:
        f.write(b"x")
    with pytest.raises(RuntimeError, match="Checksum"):
        backup.verify_backup(res["file"], cfg["BACKUP_KEY"])


def test_backup_requires_key_in_production(file_app):
    with pytest.raises(RuntimeError, match="HMS_BACKUP_KEY"):
        backup.create_backup({**file_app.config, "BACKUP_KEY": ""}, require_key=True)


def test_cli_backup_and_check_config(file_app):
    runner = file_app.test_cli_runner()
    r = runner.invoke(args=["backup"])
    assert r.exit_code == 0 and '"encrypted": true' in r.output
    r = runner.invoke(args=["check-config"])
    assert "HMS_SECRET_KEY" in r.output and "PostgreSQL" in r.output


@pytest.mark.skipif(not PG_URL, reason="needs HMS_TEST_DATABASE_URL")
def test_postgres_backup(app, tmp_path):
    cfg = {**app.config, "BACKUP_DIR": str(tmp_path), "BACKUP_KEY": backup.new_key()}
    res = backup.create_backup(cfg, require_key=True)
    assert res["file"].endswith(".pgdump.enc")
    v = backup.verify_backup(res["file"], cfg["BACKUP_KEY"])
    assert v["ok"] and v["toc_entries"] > 20


@pytest.mark.skipif(bool(PG_URL), reason="uses a fresh in-memory database")
def test_refuses_to_start_on_old_schema_without_auto_migrate():
    with pytest.raises(RuntimeError, match="migrate"):
        create_app(TestConfig, AUTO_MIGRATE=False)

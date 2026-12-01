"""Encrypted, verifiable database backups.

    flask --app run backup-key          # generate HMS_BACKUP_KEY (store it OFF the server, e.g. a vault)
    flask --app run backup              # create encrypted backup + prune old ones
    flask --app run verify-backup FILE  # decrypt and integrity-check a backup
    flask --app run restore FILE --target PATH|URL

Backups are encrypted with Fernet (AES-128-CBC + HMAC-SHA256) from the
`cryptography` package. Keep them inside the UAE (Federal Law No. 2 of 2019).
"""
import hashlib
import os
import sqlite3
import subprocess
import tempfile
import time
from datetime import datetime
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

SUFFIX_ENC = ".enc"


def new_key():
    return Fernet.generate_key().decode()


def _fernet(key):
    if not key:
        return None
    try:
        return Fernet(key.encode() if isinstance(key, str) else key)
    except (ValueError, TypeError) as e:
        raise RuntimeError("HMS_BACKUP_KEY is not a valid key; generate one with `flask --app run backup-key`") from e


def _dump(config):
    """Return the raw database dump as bytes and its file extension."""
    url = config.get("DATABASE_URL") or ""
    if url.startswith(("postgres://", "postgresql://")):
        out = subprocess.run(["pg_dump", "--format=custom", "--no-owner", "--dbname", url],
                             check=True, capture_output=True, timeout=3600)
        return out.stdout, ".pgdump"
    src_path = url[len("sqlite:///"):] if url.startswith("sqlite:///") else config["DATABASE"]
    if src_path == ":memory:":
        raise RuntimeError("Cannot back up an in-memory database")
    with tempfile.TemporaryDirectory() as tmp:
        tmp_file = Path(tmp) / "snapshot.sqlite3"
        src = sqlite3.connect(f"file:{src_path}?mode=ro", uri=True)
        dst = sqlite3.connect(tmp_file)
        with dst:
            src.backup(dst)  # consistent online snapshot, safe while the app is running
        src.close()
        dst.close()
        return tmp_file.read_bytes(), ".sqlite3"


def create_backup(config, require_key=False):
    key = config.get("BACKUP_KEY")
    if require_key and not key:
        raise RuntimeError("HMS_BACKUP_KEY must be set in production so backups are encrypted")
    data, ext = _dump(config)
    f = _fernet(key)
    payload = f.encrypt(data) if f else data
    out_dir = Path(config["BACKUP_DIR"])
    out_dir.mkdir(parents=True, exist_ok=True)
    name = f"hms-{datetime.now():%Y%m%d-%H%M%S}{ext}" + (SUFFIX_ENC if f else "")
    path = out_dir / name
    path.write_bytes(payload)
    os.chmod(path, 0o600)
    digest = hashlib.sha256(payload).hexdigest()
    (out_dir / (name + ".sha256")).write_text(f"{digest}  {name}\n")
    removed = prune(out_dir, config.get("BACKUP_RETENTION_DAYS", 35))
    return {"file": str(path), "bytes": len(payload), "encrypted": bool(f), "sha256": digest, "pruned": removed}


def prune(out_dir, days):
    if not days:
        return []
    cutoff = time.time() - days * 86400
    removed = []
    for p in Path(out_dir).glob("hms-*"):
        if p.stat().st_mtime < cutoff:
            p.unlink()
            removed.append(p.name)
    return removed


def _read(path, key):
    raw = Path(path).read_bytes()
    side = Path(str(path) + ".sha256")
    if side.exists() and side.read_text().split()[0] != hashlib.sha256(raw).hexdigest():
        raise RuntimeError("Checksum mismatch: the backup file is corrupted or was modified")
    if str(path).endswith(SUFFIX_ENC):
        f = _fernet(key)
        if not f:
            raise RuntimeError("This backup is encrypted; set HMS_BACKUP_KEY")
        try:
            return f.decrypt(raw)
        except InvalidToken as e:
            raise RuntimeError("Wrong backup key, or the backup was tampered with") from e
    return raw


def verify_backup(path, key):
    data = _read(path, key)
    if ".sqlite3" in Path(path).name:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "check.sqlite3"
            p.write_bytes(data)
            conn = sqlite3.connect(p)
            ok = conn.execute("PRAGMA integrity_check").fetchone()[0]
            counts = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                      for t in ("patients", "appointments", "invoices", "users")}
            version = conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0]
            conn.close()
        return {"ok": ok == "ok", "integrity": ok, "schema_version": version, "rows": counts}
    # PostgreSQL custom-format dump: listing its table of contents proves it is readable
    with tempfile.NamedTemporaryFile(suffix=".pgdump") as tmpf:
        tmpf.write(data)
        tmpf.flush()
        out = subprocess.run(["pg_restore", "--list", tmpf.name], capture_output=True, text=True)
    return {"ok": out.returncode == 0, "toc_entries": len(out.stdout.splitlines())}


def restore_backup(path, key, target, force=False):
    data = _read(path, key)
    if target.startswith(("postgres://", "postgresql://")):
        with tempfile.NamedTemporaryFile(suffix=".pgdump") as tmpf:
            tmpf.write(data)
            tmpf.flush()
            subprocess.run(["pg_restore", "--clean", "--if-exists", "--no-owner", "--dbname", target, tmpf.name],
                           check=True)
        return {"restored_to": "postgresql"}
    t = Path(target)
    if t.exists() and not force:
        raise RuntimeError(f"{t} exists; pass --force to overwrite (stop the app first)")
    t.parent.mkdir(parents=True, exist_ok=True)
    t.write_bytes(data)
    return {"restored_to": str(t)}

"""Tiny PostgreSQL client used ONLY to run the test suite against a real
PostgreSQL server where no driver package is installed.

It speaks the PostgreSQL v3 wire protocol (simple-query mode, trust/cleartext/MD5
auth) and inlines parameters as escaped literals. Production must use psycopg,
which db.py loads automatically. Usage:

    HMS_TEST_DATABASE_URL=postgresql://hms@127.0.0.1:55432/hms_test pytest
"""
import hashlib
import socket
import struct
from datetime import date, datetime
from urllib.parse import unquote, urlparse

_INT = {20, 21, 23, 26}
_FLOAT = {700, 701, 1700}
_BOOL = {16}


class PgError(Exception):
    pass


def _literal(v):
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, (datetime, date)):
        v = v.isoformat()
    return "'" + str(v).replace("'", "''") + "'"


def _inline(sql, params):
    if not params:
        return sql
    out, i, n, quote = [], 0, 0, False
    while i < len(sql):
        c = sql[i]
        if c == "'":
            quote = not quote
        if not quote and sql.startswith("%s", i):
            out.append(_literal(params[n]))
            n += 1
            i += 2
            continue
        out.append(c)
        i += 1
    if n != len(params):
        raise PgError(f"placeholder count mismatch: {n} vs {len(params)}")
    return "".join(out)


class Cursor:
    def __init__(self, rows):
        self._rows = rows

    def fetchall(self):
        rows, self._rows = self._rows, []
        return rows

    def fetchone(self):
        return self._rows.pop(0) if self._rows else None


class Connection:
    def __init__(self, url):
        u = urlparse(url)
        self.sock = socket.create_connection((u.hostname or "127.0.0.1", u.port or 5432))
        self.user, self.password = unquote(u.username or "postgres"), unquote(u.password or "")
        params = f"user\0{self.user}\0database\0{u.path.lstrip('/') or self.user}\0client_encoding\0UTF8\0\0".encode()
        self.sock.sendall(struct.pack("!ii", len(params) + 8, 196608) + params)
        self.in_tx = False
        self._read_until_ready()

    # -- protocol
    def _recv(self, n):
        buf = b""
        while len(buf) < n:
            chunk = self.sock.recv(n - len(buf))
            if not chunk:
                raise PgError("connection closed")
            buf += chunk
        return buf

    def _msg(self):
        t = self._recv(1)
        length = struct.unpack("!i", self._recv(4))[0]
        return t, self._recv(length - 4)

    def _send(self, t, payload):
        self.sock.sendall(t + struct.pack("!i", len(payload) + 4) + payload)

    def _read_until_ready(self):
        rows, cols, error = [], None, None
        while True:
            t, data = self._msg()
            if t == b"R":
                code = struct.unpack("!i", data[:4])[0]
                if code == 3:
                    self._send(b"p", self.password.encode() + b"\0")
                elif code == 5:
                    inner = hashlib.md5((self.password + self.user).encode()).hexdigest()
                    self._send(b"p", b"md5" + hashlib.md5(inner.encode() + data[4:8]).hexdigest().encode() + b"\0")
                elif code != 0:
                    raise PgError(f"unsupported auth method {code}")
            elif t == b"T":
                cols, pos = [], 2
                for _ in range(struct.unpack("!h", data[:2])[0]):
                    end = data.index(b"\0", pos)
                    name = data[pos:end].decode()
                    oid = struct.unpack("!i", data[end + 7:end + 11])[0]
                    cols.append((name, oid))
                    pos = end + 19
            elif t == b"D":
                row, pos = {}, 2
                for name, oid in cols:
                    ln = struct.unpack("!i", data[pos:pos + 4])[0]
                    pos += 4
                    if ln == -1:
                        row[name] = None
                        continue
                    s = data[pos:pos + ln].decode()
                    pos += ln
                    row[name] = int(s) if oid in _INT else float(s) if oid in _FLOAT else (s == "t") if oid in _BOOL else s
                rows.append(row)
            elif t == b"E":
                fields = {f[:1]: f[1:].decode() for f in data.split(b"\0") if f}
                error = PgError(f"{fields.get(b'S', '')} {fields.get(b'C', '')}: {fields.get(b'M', '')}")
            elif t == b"Z":
                if error:
                    raise error
                return rows
            # S (parameter status), K (key data), C (complete), N (notice), I (empty) are ignored

    def _query(self, sql):
        self._send(b"Q", sql.encode() + b"\0")
        return self._read_until_ready()

    # -- DB-API-ish surface used by hms.db
    def execute(self, sql, params=()):
        if not self.in_tx:
            self._query("BEGIN")
            self.in_tx = True
        return Cursor(self._query(_inline(sql, tuple(params))))

    def commit(self):
        if self.in_tx:
            self._query("COMMIT")
            self.in_tx = False

    def rollback(self):
        if self.in_tx:
            self._query("ROLLBACK")
            self.in_tx = False

    def close(self):
        try:
            self._send(b"X", b"")
        finally:
            self.sock.close()


def connect(url):
    return Connection(url)

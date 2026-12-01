# Security and Operations Guide

## Production checklist

Run `flask --app run check-config` on the server. With `HMS_ENV=production`
the app **refuses to start** if the secret key is weak or demo data is enabled.

| Setting | Production value |
|---|---|
| `HMS_ENV` | `production` |
| `HMS_SECRET_KEY` | 32+ random characters (also protects stored two-step-login secrets: changing it means users must set up two-step login again) |
| `HMS_SEED_DEMO_DATA` | `0` |
| `HMS_DATABASE_URL` | `postgresql://...` |
| `HMS_MFA_REQUIRED_ROLES` | at least `admin,doctor,billing` |
| `HMS_BACKUP_KEY` | generated with `flask --app run backup-key`, with a copy stored off the server |
| `HMS_AUTO_MIGRATE` | `0` when running several workers (run `flask --app run migrate` once per deploy) |

## Database: PostgreSQL

```bash
createdb hms
export HMS_DATABASE_URL=postgresql://hms:<password>@<host>:5432/hms
flask --app run migrate                 # creates / upgrades the schema
flask --app run create-admin <username> # first administrator
gunicorn -w 4 -b 127.0.0.1:8000 run:app
```

* Application SQL is written once and translated automatically for PostgreSQL
  (`hms/db.py`); the full test suite runs against both SQLite and PostgreSQL 16:
  `HMS_TEST_DATABASE_URL=postgresql://user@host/hms_test pytest`.
* Schema changes live in `hms/migrations.py` and are tracked in the
  `schema_migrations` table. Never edit a migration that has shipped; add a new one.
* Host the database in a UAE region and turn on disk encryption at the
  provider (encryption at rest), plus TLS between the app and the database
  (`?sslmode=require` in the URL).
* Put the app behind a reverse proxy (nginx, a cloud load balancer) that
  terminates HTTPS. The app sends HSTS headers in production.

## Staff accounts

| Control | Default | Setting |
|---|---|---|
| Password policy | 12+ chars, upper, lower, number, symbol, not the username, not a common password | `HMS_PASSWORD_MIN_LENGTH` |
| Password expiry | 90 days | `HMS_PASSWORD_MAX_AGE_DAYS` (0 = off) |
| Lockout | 5 failed attempts → 15 minutes | `HMS_LOCKOUT_THRESHOLD`, `HMS_LOCKOUT_MINUTES` |
| Session length | 12 hours | `HMS_TOKEN_TTL_HOURS` |
| Idle sign-out | 30 minutes | `HMS_TOKEN_IDLE_MINUTES` |
| Login rate limit | 10 per minute per IP | `HMS_RATE_LIMIT_LOGIN_PER_MIN` |
| Public chat rate limit | 30 per minute per IP | `HMS_RATE_LIMIT_PUBLIC_PER_MIN` |

* **Two-step login** uses standard 6-digit authenticator codes (Google
  Authenticator, Microsoft Authenticator, Authy). Staff set it up on the
  **Account** tab. Roles in `HMS_MFA_REQUIRED_ROLES` can't use anything else
  until they do.
* **New users** created by an admin get a temporary password and must change
  it at first sign-in. Changing a password signs out the user's other devices.
* **Admin actions:** unlock an account, reset a password (forces a change),
  reset two-step login (for a lost phone), deactivate a user. All are audited.
* Session tokens are stored only as SHA-256 hashes; two-step-login secrets are
  encrypted with a key derived from `HMS_SECRET_KEY`.
* The rate limiter is in-memory per process. With several workers, also limit
  `/api/auth/login`, `/api/ai/*` at the reverse proxy.

## Audit trail

Every patient-record read and change, login, failed login, lockout, password
and two-step-login change, WhatsApp inbox view and staff reply is written to
`audit_log` (admin: `GET /api/auth/audit`). Keep it for at least as long as
clinical records.

## Backups

```bash
flask --app run backup-key                     # once; store the key in a vault, not only on the server
flask --app run backup                         # encrypted snapshot + checksum, prunes > 35 days
flask --app run verify-backup <file>           # decrypts and integrity-checks
flask --app run restore <file> --target <path or postgresql:// URL>
```

* SQLite backups are consistent online snapshots; PostgreSQL backups use
  `pg_dump` (custom format), so the `pg_dump` client must be installed.
* Files are encrypted (Fernet: AES with an HMAC integrity check) and have a
  `.sha256` checksum, so tampering or a wrong key is detected before restore.
* Schedule `backup` at least daily, copy the files to separate storage **inside
  the UAE**, and run `verify-backup` on a copy regularly. A backup you have
  never restored is not a backup: rehearse a restore every quarter.
* Health records must be kept for at least 25 years after the patient's last
  visit (UAE ICT Health Law); plan archive storage accordingly.

## Still to do before go-live

* Independent penetration test.
* Centralised logging/monitoring (failed logins, lockouts, 5xx errors).
* Shared rate limiting (e.g. Redis) if running more than one server.
* Single sign-on with the hospital's identity provider, if they require it.

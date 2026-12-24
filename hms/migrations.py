"""Versioned schema migrations, applied in order by ``db.migrate()``.

Version 1 is ``schema.sql``. Add new migrations to the end of this list; never
edit one that has shipped. SQL uses the portable dialect (see ``db.py``).
"""

MIGRATIONS = [
    (2, "whatsapp channel", """
        ALTER TABLE patients ADD COLUMN whatsapp_opt_out INTEGER NOT NULL DEFAULT 0;
        ALTER TABLE chat_sessions ADD COLUMN channel TEXT NOT NULL DEFAULT 'web';
        ALTER TABLE chat_sessions ADD COLUMN needs_human INTEGER NOT NULL DEFAULT 0;
        ALTER TABLE chat_sessions ADD COLUMN last_user_message_at TEXT;
        ALTER TABLE appointments ADD COLUMN reminder_sent_at TEXT;

        CREATE TABLE IF NOT EXISTS whatsapp_messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            wamid TEXT UNIQUE,
            direction TEXT NOT NULL CHECK (direction IN ('in','out')),
            phone TEXT NOT NULL,
            msg_type TEXT NOT NULL DEFAULT 'text',
            body TEXT,
            status TEXT NOT NULL DEFAULT 'received',
            error TEXT,
            appointment_id INTEGER REFERENCES appointments(id),
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE INDEX IF NOT EXISTS idx_wa_phone ON whatsapp_messages(phone, id);
    """),
    (3, "security hardening", """
        ALTER TABLE users ADD COLUMN failed_logins INTEGER NOT NULL DEFAULT 0;
        ALTER TABLE users ADD COLUMN locked_until TEXT;
        ALTER TABLE users ADD COLUMN mfa_secret TEXT;
        ALTER TABLE users ADD COLUMN mfa_enabled INTEGER NOT NULL DEFAULT 0;
        ALTER TABLE users ADD COLUMN must_change_password INTEGER NOT NULL DEFAULT 0;
        ALTER TABLE users ADD COLUMN password_changed_at TEXT;
        ALTER TABLE users ADD COLUMN last_login_at TEXT;

        -- Tokens are now stored as SHA-256 hashes; existing sessions are signed out.
        DROP TABLE IF EXISTS auth_tokens;
        CREATE TABLE auth_tokens (
            token_hash TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            kind TEXT NOT NULL DEFAULT 'session' CHECK (kind IN ('session','mfa_pending')),
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            expires_at TEXT NOT NULL,
            last_seen_at TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_tokens_user ON auth_tokens(user_id);
    """),
    (4, "india market", """
        -- National health ID for India (ABHA) and masked Aadhaar (last 4 digits only, never the full number)
        ALTER TABLE patients ADD COLUMN abha_number TEXT;
        ALTER TABLE patients ADD COLUMN abha_address TEXT;
        ALTER TABLE patients ADD COLUMN aadhaar_last4 TEXT;
        ALTER TABLE patients ADD COLUMN state TEXT;
        ALTER TABLE patients ADD COLUMN pmjay_id TEXT;
        CREATE UNIQUE INDEX IF NOT EXISTS idx_patients_abha ON patients(abha_number);
        -- Explicit tax rate per item (overrides the market's category default, e.g. GST 5% / 0% medicines)
        ALTER TABLE services ADD COLUMN tax_rate REAL;
        ALTER TABLE medicines ADD COLUMN tax_rate REAL;
        ALTER TABLE departments ADD COLUMN name_hi TEXT;
    """),
]

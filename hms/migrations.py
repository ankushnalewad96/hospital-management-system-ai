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
    (5, "indian hospital workflow", {
        # SQLite cannot change a CHECK constraint in place: rebuild users (new 'lab' role) and payments
        # (UPI, net banking, cheque, deposit). Foreign keys are off only for this rebuild.
        "sqlite": """
            PRAGMA foreign_keys = OFF;
            CREATE TABLE users_new (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                full_name TEXT NOT NULL,
                role TEXT NOT NULL CHECK (role IN ('admin','doctor','nurse','receptionist','pharmacist','billing','lab')),
                staff_id INTEGER REFERENCES staff(id),
                active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL DEFAULT (datetime('now')),
                failed_logins INTEGER NOT NULL DEFAULT 0,
                locked_until TEXT,
                mfa_secret TEXT,
                mfa_enabled INTEGER NOT NULL DEFAULT 0,
                must_change_password INTEGER NOT NULL DEFAULT 0,
                password_changed_at TEXT,
                last_login_at TEXT
            );
            INSERT INTO users_new (id, username, password_hash, full_name, role, staff_id, active, created_at,
                failed_logins, locked_until, mfa_secret, mfa_enabled, must_change_password, password_changed_at, last_login_at)
              SELECT id, username, password_hash, full_name, role, staff_id, active, created_at,
                failed_logins, locked_until, mfa_secret, mfa_enabled, must_change_password, password_changed_at, last_login_at
              FROM users;
            DROP TABLE users;
            ALTER TABLE users_new RENAME TO users;
            CREATE TABLE payments_new (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                invoice_id INTEGER NOT NULL REFERENCES invoices(id),
                amount REAL NOT NULL,
                method TEXT NOT NULL CHECK (method IN ('cash','card','bank_transfer','insurance','apple_pay',
                                                       'upi','net_banking','cheque','deposit')),
                reference TEXT,
                paid_at TEXT NOT NULL DEFAULT (datetime('now'))
            );
            INSERT INTO payments_new (id, invoice_id, amount, method, reference, paid_at)
              SELECT id, invoice_id, amount, method, reference, paid_at FROM payments;
            DROP TABLE payments;
            ALTER TABLE payments_new RENAME TO payments;
        """,
        "postgresql": """
            ALTER TABLE users DROP CONSTRAINT IF EXISTS users_role_check;
            ALTER TABLE users ADD CONSTRAINT users_role_check
              CHECK (role IN ('admin','doctor','nurse','receptionist','pharmacist','billing','lab'));
            ALTER TABLE payments DROP CONSTRAINT IF EXISTS payments_method_check;
            ALTER TABLE payments ADD CONSTRAINT payments_method_check
              CHECK (method IN ('cash','card','bank_transfer','insurance','apple_pay','upi','net_banking','cheque','deposit'));
        """,
        "common": """
            -- Prescriptions in Indian style: 1-0-1 dose pattern, before/after food, instructions
            ALTER TABLE prescription_items ADD COLUMN dose_pattern TEXT;
            ALTER TABLE prescription_items ADD COLUMN food_timing TEXT;
            ALTER TABLE prescription_items ADD COLUMN instructions TEXT;
            -- Pharmacy: HSN codes, drug schedule (OTC / H / H1 / X), batch on bills
            ALTER TABLE medicines ADD COLUMN hsn_code TEXT;
            ALTER TABLE medicines ADD COLUMN schedule TEXT NOT NULL DEFAULT 'OTC';
            ALTER TABLE services ADD COLUMN sac_code TEXT;
            ALTER TABLE invoice_items ADD COLUMN hsn_sac TEXT;
            ALTER TABLE invoice_items ADD COLUMN batch_no TEXT;
            ALTER TABLE invoice_items ADD COLUMN mrp REAL;
            ALTER TABLE stock_movements ADD COLUMN batch_id INTEGER;
            -- Medico-legal cases, packages and payer on admissions; consulting room for token display
            ALTER TABLE encounters ADD COLUMN is_mlc INTEGER NOT NULL DEFAULT 0;
            ALTER TABLE encounters ADD COLUMN mlc_number TEXT;
            ALTER TABLE admissions ADD COLUMN is_mlc INTEGER NOT NULL DEFAULT 0;
            ALTER TABLE admissions ADD COLUMN mlc_number TEXT;
            ALTER TABLE admissions ADD COLUMN police_station TEXT;
            ALTER TABLE admissions ADD COLUMN package_id INTEGER;
            ALTER TABLE admissions ADD COLUMN payer TEXT NOT NULL DEFAULT 'self';
            ALTER TABLE admissions ADD COLUMN insurer_id INTEGER;
            ALTER TABLE patients ADD COLUMN sms_opt_out INTEGER NOT NULL DEFAULT 0;
            ALTER TABLE staff ADD COLUMN room TEXT;

            CREATE TABLE IF NOT EXISTS medicine_batches (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                medicine_id INTEGER NOT NULL REFERENCES medicines(id),
                batch_no TEXT NOT NULL,
                expiry_date TEXT NOT NULL,
                mrp REAL NOT NULL,
                purchase_price REAL,
                qty INTEGER NOT NULL DEFAULT 0,
                supplier TEXT,
                received_at TEXT NOT NULL DEFAULT (datetime('now')),
                UNIQUE (medicine_id, batch_no)
            );
            CREATE TABLE IF NOT EXISTS schedule_register (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT NOT NULL DEFAULT (datetime('now')),
                schedule TEXT NOT NULL,
                medicine_id INTEGER NOT NULL REFERENCES medicines(id),
                medicine_name TEXT NOT NULL,
                batch_no TEXT,
                quantity INTEGER NOT NULL,
                patient_id INTEGER REFERENCES patients(id),
                patient_name TEXT NOT NULL,
                patient_address TEXT,
                prescriber_name TEXT NOT NULL,
                prescription_id INTEGER REFERENCES prescriptions(id)
            );
            CREATE TABLE IF NOT EXISTS opd_tokens (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                token_date TEXT NOT NULL,
                department_id INTEGER NOT NULL REFERENCES departments(id),
                doctor_id INTEGER REFERENCES staff(id),
                token_no INTEGER NOT NULL,
                label TEXT NOT NULL,
                patient_id INTEGER REFERENCES patients(id),
                appointment_id INTEGER REFERENCES appointments(id),
                priority TEXT NOT NULL DEFAULT 'normal'
                    CHECK (priority IN ('normal','senior','disabled','pregnant','emergency')),
                status TEXT NOT NULL DEFAULT 'waiting'
                    CHECK (status IN ('waiting','called','in_consult','done','skipped','cancelled')),
                room TEXT,
                created_at TEXT NOT NULL DEFAULT (datetime('now')),
                called_at TEXT,
                done_at TEXT,
                UNIQUE (token_date, department_id, token_no)
            );
            CREATE INDEX IF NOT EXISTS idx_tokens_day ON opd_tokens(token_date, department_id, status);
            CREATE TABLE IF NOT EXISTS deposits (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                admission_id INTEGER NOT NULL REFERENCES admissions(id),
                kind TEXT NOT NULL DEFAULT 'deposit' CHECK (kind IN ('deposit','refund')),
                amount REAL NOT NULL,
                method TEXT NOT NULL,
                reference TEXT,
                received_at TEXT NOT NULL DEFAULT (datetime('now'))
            );
            CREATE TABLE IF NOT EXISTS admission_charges (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                admission_id INTEGER NOT NULL REFERENCES admissions(id),
                item_type TEXT NOT NULL DEFAULT 'service',
                code TEXT,
                description TEXT NOT NULL,
                quantity REAL NOT NULL DEFAULT 1,
                unit_price REAL NOT NULL,
                vat_rate REAL NOT NULL DEFAULT 0,
                hsn_sac TEXT,
                batch_no TEXT,
                mrp REAL,
                line_total REAL NOT NULL,
                source TEXT,
                posted_by TEXT,
                posted_at TEXT NOT NULL DEFAULT (datetime('now'))
            );
            CREATE TABLE IF NOT EXISTS packages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                code TEXT UNIQUE NOT NULL,
                name TEXT NOT NULL,
                scheme TEXT NOT NULL DEFAULT 'hospital',
                specialty TEXT,
                price REAL NOT NULL,
                includes_days INTEGER NOT NULL DEFAULT 1
            );
            CREATE TABLE IF NOT EXISTS preauths (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                admission_id INTEGER NOT NULL REFERENCES admissions(id),
                insurer_id INTEGER REFERENCES insurers(id),
                stage TEXT NOT NULL CHECK (stage IN ('initial','enhancement','final')),
                requested_amount REAL NOT NULL,
                approved_amount REAL,
                status TEXT NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending','approved','partially_approved','query','rejected')),
                diagnosis TEXT,
                icd10_codes TEXT,
                reference TEXT,
                remarks TEXT,
                requested_at TEXT NOT NULL DEFAULT (datetime('now')),
                decided_at TEXT
            );
            CREATE TABLE IF NOT EXISTS lab_tests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                code TEXT UNIQUE NOT NULL,
                name TEXT NOT NULL,
                category TEXT NOT NULL DEFAULT 'lab' CHECK (category IN ('lab','radiology')),
                sample_type TEXT,
                unit TEXT,
                ref_low REAL,
                ref_high REAL,
                ref_text TEXT,
                critical_low REAL,
                critical_high REAL,
                price REAL NOT NULL DEFAULT 0,
                tat_hours INTEGER NOT NULL DEFAULT 24,
                sac_code TEXT
            );
            CREATE TABLE IF NOT EXISTS lab_orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_no TEXT UNIQUE NOT NULL,
                patient_id INTEGER NOT NULL REFERENCES patients(id),
                doctor_id INTEGER REFERENCES staff(id),
                admission_id INTEGER REFERENCES admissions(id),
                encounter_id INTEGER REFERENCES encounters(id),
                priority TEXT NOT NULL DEFAULT 'routine' CHECK (priority IN ('routine','urgent','stat')),
                status TEXT NOT NULL DEFAULT 'ordered'
                    CHECK (status IN ('ordered','collected','resulted','verified','cancelled')),
                sample_id TEXT,
                clinical_notes TEXT,
                invoice_id INTEGER REFERENCES invoices(id),
                ordered_at TEXT NOT NULL DEFAULT (datetime('now')),
                collected_at TEXT,
                resulted_at TEXT,
                verified_at TEXT,
                verified_by TEXT
            );
            CREATE TABLE IF NOT EXISTS lab_order_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id INTEGER NOT NULL REFERENCES lab_orders(id) ON DELETE CASCADE,
                test_id INTEGER NOT NULL REFERENCES lab_tests(id),
                result_value REAL,
                result_text TEXT,
                flag TEXT,
                resulted_at TEXT
            );
            CREATE TABLE IF NOT EXISTS print_tickets (
                ticket_hash TEXT PRIMARY KEY,
                kind TEXT NOT NULL,
                object_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                expires_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS sms_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                phone TEXT NOT NULL,
                template TEXT NOT NULL,
                body TEXT NOT NULL,
                dlt_template_id TEXT,
                status TEXT NOT NULL DEFAULT 'queued',
                provider_id TEXT,
                error TEXT,
                created_at TEXT NOT NULL DEFAULT (datetime('now'))
            )
        """,
    }),
]

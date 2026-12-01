-- Base schema (migration 1). Written in portable SQL: hms/db.py translates it for PostgreSQL.
-- Tables are ordered so every foreign key points at an existing table.

-- ---------- Organisation ----------
CREATE TABLE IF NOT EXISTS departments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT UNIQUE NOT NULL,
    name_en TEXT NOT NULL,
    name_ar TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS staff (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    full_name TEXT NOT NULL,
    full_name_ar TEXT,
    role TEXT NOT NULL CHECK (role IN ('doctor','nurse','receptionist','pharmacist','billing','admin','technician')),
    department_id INTEGER REFERENCES departments(id),
    specialty TEXT,
    license_no TEXT,              -- DHA / DOH / MOHAP professional licence
    license_expiry TEXT,
    languages TEXT DEFAULT 'en',  -- comma separated ISO codes, e.g. en,ar,hi
    phone TEXT,
    email TEXT,
    consultation_fee REAL DEFAULT 0,
    shift_start INTEGER DEFAULT 8,
    shift_end INTEGER DEFAULT 17,
    working_days TEXT DEFAULT '0,1,2,3,4',
    active INTEGER NOT NULL DEFAULT 1
);

-- ---------- Security ----------
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    full_name TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('admin','doctor','nurse','receptionist','pharmacist','billing')),
    staff_id INTEGER REFERENCES staff(id),
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS auth_tokens (
    token TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL DEFAULT (datetime('now')),
    user_id INTEGER,
    username TEXT,
    action TEXT NOT NULL,
    entity TEXT NOT NULL,
    entity_id TEXT,
    ip TEXT,
    detail TEXT
);

-- ---------- Patients & insurance ----------
CREATE TABLE IF NOT EXISTS insurers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE NOT NULL,
    payer_code TEXT,
    default_copay_pct REAL DEFAULT 20,
    requires_preauth_over REAL DEFAULT 1000
);

CREATE TABLE IF NOT EXISTS patients (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    mrn TEXT UNIQUE NOT NULL,
    first_name TEXT NOT NULL,
    last_name TEXT NOT NULL,
    full_name_ar TEXT,
    gender TEXT CHECK (gender IN ('M','F')),
    dob TEXT,
    emirates_id TEXT UNIQUE,
    passport_no TEXT,
    nationality TEXT,
    phone TEXT,
    email TEXT,
    emirate TEXT,
    address TEXT,
    preferred_language TEXT DEFAULT 'en',
    blood_group TEXT,
    allergies TEXT,
    chronic_conditions TEXT,
    insurer_id INTEGER REFERENCES insurers(id),
    insurance_member_id TEXT,
    insurance_expiry TEXT,
    emergency_contact_name TEXT,
    emergency_contact_phone TEXT,
    hie_consent INTEGER NOT NULL DEFAULT 0,  -- consent to share via NABIDH / Malaffi / Riayati
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- ---------- Clinical ----------
CREATE TABLE IF NOT EXISTS appointments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    patient_id INTEGER NOT NULL REFERENCES patients(id),
    doctor_id INTEGER NOT NULL REFERENCES staff(id),
    department_id INTEGER REFERENCES departments(id),
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'booked' CHECK (status IN ('booked','checked_in','completed','cancelled','no_show')),
    reason TEXT,
    triage_level INTEGER,
    no_show_risk REAL,
    source TEXT DEFAULT 'front_desk',   -- front_desk | ai_receptionist | api
    booked_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_appt_doctor_time ON appointments(doctor_id, start_time);

CREATE INDEX IF NOT EXISTS idx_appt_patient ON appointments(patient_id);

CREATE TABLE IF NOT EXISTS encounters (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    patient_id INTEGER NOT NULL REFERENCES patients(id),
    doctor_id INTEGER REFERENCES staff(id),
    appointment_id INTEGER REFERENCES appointments(id),
    encounter_type TEXT NOT NULL DEFAULT 'outpatient',
    chief_complaint TEXT,
    notes TEXT,
    diagnosis_text TEXT,
    icd10_codes TEXT,
    vitals TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- ---------- Wards & billing ----------
CREATE TABLE IF NOT EXISTS services (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT UNIQUE NOT NULL,       -- CPT / DSL code
    description TEXT NOT NULL,
    price REAL NOT NULL,
    vat_category TEXT NOT NULL DEFAULT 'zero' CHECK (vat_category IN ('zero','standard','exempt'))
);

CREATE TABLE IF NOT EXISTS wards (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE NOT NULL,
    ward_type TEXT NOT NULL CHECK (ward_type IN ('general','icu','maternity','pediatric','private','isolation')),
    gender_policy TEXT DEFAULT 'mixed' CHECK (gender_policy IN ('male','female','mixed')),
    daily_rate REAL NOT NULL DEFAULT 500
);

CREATE TABLE IF NOT EXISTS beds (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ward_id INTEGER NOT NULL REFERENCES wards(id),
    bed_no TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'available' CHECK (status IN ('available','occupied','cleaning','maintenance')),
    UNIQUE (ward_id, bed_no)
);

CREATE TABLE IF NOT EXISTS admissions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    patient_id INTEGER NOT NULL REFERENCES patients(id),
    bed_id INTEGER NOT NULL REFERENCES beds(id),
    attending_doctor_id INTEGER REFERENCES staff(id),
    reason TEXT,
    admitted_at TEXT NOT NULL DEFAULT (datetime('now')),
    expected_discharge TEXT,
    discharged_at TEXT,
    discharge_summary TEXT,
    status TEXT NOT NULL DEFAULT 'admitted' CHECK (status IN ('admitted','discharged'))
);

CREATE TABLE IF NOT EXISTS invoices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_no TEXT UNIQUE NOT NULL,
    patient_id INTEGER NOT NULL REFERENCES patients(id),
    encounter_id INTEGER REFERENCES encounters(id),
    admission_id INTEGER REFERENCES admissions(id),
    insurer_id INTEGER REFERENCES insurers(id),
    subtotal REAL NOT NULL DEFAULT 0,
    vat_amount REAL NOT NULL DEFAULT 0,
    total REAL NOT NULL DEFAULT 0,
    insurer_share REAL NOT NULL DEFAULT 0,
    patient_share REAL NOT NULL DEFAULT 0,
    paid_amount REAL NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','issued','partially_paid','paid','void')),
    icd10_codes TEXT,
    claim_status TEXT DEFAULT 'not_submitted',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS invoice_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_id INTEGER NOT NULL REFERENCES invoices(id) ON DELETE CASCADE,
    item_type TEXT NOT NULL DEFAULT 'service',  -- service | medicine | bed
    code TEXT,
    description TEXT NOT NULL,
    quantity REAL NOT NULL DEFAULT 1,
    unit_price REAL NOT NULL,
    vat_rate REAL NOT NULL DEFAULT 0,
    line_total REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS payments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_id INTEGER NOT NULL REFERENCES invoices(id),
    amount REAL NOT NULL,
    method TEXT NOT NULL CHECK (method IN ('cash','card','bank_transfer','insurance','apple_pay')),
    reference TEXT,
    paid_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- ---------- Pharmacy ----------
CREATE TABLE IF NOT EXISTS medicines (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT UNIQUE NOT NULL,          -- e.g. Dubai Drug Code (DDC)
    name TEXT NOT NULL,
    generic_name TEXT NOT NULL,
    form TEXT,
    strength TEXT,
    unit_price REAL NOT NULL,
    stock_qty INTEGER NOT NULL DEFAULT 0,
    reorder_level INTEGER NOT NULL DEFAULT 20,
    expiry_date TEXT,
    mohap_registered INTEGER NOT NULL DEFAULT 1,  -- registered => zero-rated VAT
    controlled INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS prescriptions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    patient_id INTEGER NOT NULL REFERENCES patients(id),
    doctor_id INTEGER NOT NULL REFERENCES staff(id),
    encounter_id INTEGER REFERENCES encounters(id),
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','dispensed','cancelled')),
    warnings TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS prescription_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    prescription_id INTEGER NOT NULL REFERENCES prescriptions(id) ON DELETE CASCADE,
    medicine_id INTEGER NOT NULL REFERENCES medicines(id),
    dose TEXT,
    frequency TEXT,
    duration_days INTEGER,
    quantity INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS stock_movements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    medicine_id INTEGER NOT NULL REFERENCES medicines(id),
    change INTEGER NOT NULL,
    reason TEXT NOT NULL,
    ts TEXT NOT NULL DEFAULT (datetime('now'))
);

-- ---------- AI ----------
CREATE TABLE IF NOT EXISTS kb_documents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    language TEXT DEFAULT 'en',
    source TEXT DEFAULT 'admin',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS chat_sessions (
    id TEXT PRIMARY KEY,
    state TEXT NOT NULL DEFAULT '{}',
    language TEXT DEFAULT 'en',
    patient_id INTEGER REFERENCES patients(id),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS chat_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL REFERENCES chat_sessions(id) ON DELETE CASCADE,
    sender TEXT NOT NULL CHECK (sender IN ('user','bot')),
    message TEXT NOT NULL,
    intent TEXT,
    ts TEXT NOT NULL DEFAULT (datetime('now'))
);

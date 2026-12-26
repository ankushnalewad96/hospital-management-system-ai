# AI Hospital Management System — UAE & India

An AI-powered hospital management system for clinics and hospitals in the
**UAE and India** (switch with `HMS_MARKET=AE` or `HMS_MARKET=IN`). It runs on **Flask** with **PostgreSQL** (production) or
**SQLite** (development), needs **no external AI API keys**, works in
**English, Arabic, Hindi and Marathi**, and lets patients book on **WhatsApp**.

## Features

| Module | What it does |
|---|---|
| **Patients** | Registration with Emirates ID validation, UAE phone normalisation, Arabic names, allergies, insurance, NABIDH consent, encounters with ICD-10 suggestions |
| **Doctors & staff** | Departments (EN/AR), DHA licence numbers and expiry alerts, languages spoken, shifts and working days |
| **Appointments** | Smart slot finder, auto-assigns a doctor, prevents double-booking, reschedule/cancel, no-show risk on every booking |
| **Billing** | AED tax invoices, VAT (0% for treatment and preventive care, 5% for cosmetic and unregistered items), insurer co-pay split, payments, insurance claim pre-check and claim lifecycle |
| **Pharmacy** | Medicine stock, prescriptions with allergy and interaction checks (blocks unsafe ones without an override reason), dispensing with automatic invoice, reorder and expiry forecast |
| **Beds & admissions** | Wards with gender policy, AI bed allocation (ICU, maternity, pediatric, isolation), transfer, discharge with bed-day billing, 24-hour occupancy forecast |
| **WhatsApp** | Patients book, check and cancel on WhatsApp with tap-to-pick lists; recognised by their number; emergencies screened; staff inbox with human handoff; template reminders with STOP/START opt-out. See [docs/WHATSAPP_SETUP.md](docs/WHATSAPP_SETUP.md) |
| **AI Receptionist** | Bilingual chat that detects emergencies (directs to 998), triages symptoms, identifies patients by Emirates ID, mobile or MRN, registers new patients, books, lists and cancels appointments, and answers FAQs |
| **RAG knowledge base** | BM25 search over `knowledge/*.md` plus documents added through the API. Answers are taken word-for-word from your documents and cite the source, so the bot cannot make up policies |
| **Security** | 7 roles (incl. lab), two-step login (authenticator app), password policy and expiry, account lockout, idle sign-out, hashed session tokens, rate limiting, audit log of every patient-record access, production safety checks. See [docs/SECURITY_AND_OPERATIONS.md](docs/SECURITY_AND_OPERATIONS.md) |
| **OPD token queue** | Tokens per department per day with priority (senior, pregnant, disabled, emergency), call-next, wait estimates, check-in from appointments, public "now serving" TV display with voice call-out (`/queue`) |
| **IPD billing** | Advance deposits and refunds, running charges from wards, pharmacy and lab, interim bill at any time, cashless pre-authorisation stages with the insurer share capped at approval, PM-JAY / hospital packages |
| **Lab & radiology** | Test master, orders, sample IDs, results with high/low/critical flags, verification, report printing, SMS when ready |
| **Printing** | Tax invoice (GST/VAT, HSN/SAC, amount in words), interim bill, prescription (1-0-1 dosing in Hindi/Marathi/Arabic), discharge summary, lab report, 80 mm token slip |
| **India extras** | UPI with UTR, MRP batches with FEFO and expiry report, Schedule H1/X register, drug licence on bills, medico-legal case (MLC) flag and register, SMS with TRAI DLT templates. See [docs/INDIA_MARKET_READINESS.md](docs/INDIA_MARKET_READINESS.md) |
| **Operations** | PostgreSQL or SQLite with versioned migrations, encrypted and verifiable backups, restore, `check-config` |

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python run.py
```

* Staff console: http://127.0.0.1:5000/
* AI receptionist (patient-facing): http://127.0.0.1:5000/chat

On first run the database is created in `instance/hms.sqlite3` and filled with
fictional demo data. Demo logins (change these before any real use):

| Username | Password | Role |
|---|---|---|
| admin | Admin@12345 | admin |
| dr.ahmed | Demo@12345 | doctor |
| nurse.fatima | Demo@12345 | nurse |
| reception | Demo@12345 | receptionist |
| pharmacy | Demo@12345 | pharmacist |
| billing | Demo@12345 | billing |
| lab | Demo@12345 | lab |

Copy `.env.example` to `.env` to configure the facility, database, WhatsApp
and security settings.

## UAE or India

| | `HMS_MARKET=AE` (default) | `HMS_MARKET=IN` |
|---|---|---|
| Money & tax | AED, VAT | ₹ INR, GST (CGST/SGST, ₹5,000 room-rent rule, 5%/0% medicines) |
| Patient ID | Emirates ID | ABHA number/address; Aadhaar checked but only last 4 digits stored |
| Languages | English, Arabic | English, Hindi (+ Hinglish), Marathi, Arabic for Gulf patients |
| Emergency | 998 | 108 / 112 |
| Insurance | eClaimLink-style checks | PM-JAY, CGHS, TPA cashless pre-authorisation |

Live demos: UAE https://hms-ai-demo.onrender.com · India https://hms-ai-india.onrender.com
Details: [docs/INDIA_MARKET_READINESS.md](docs/INDIA_MARKET_READINESS.md), [docs/UAE_MARKET_READINESS.md](docs/UAE_MARKET_READINESS.md).

## Put a public demo online (free)

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/ankushnalewad96/hospital-management-system-ai)

Click the button, sign in to Render with GitHub, and press **Apply**. Render reads
`render.yaml` and starts a free public demo in demo mode: fictional data, a warning
banner, the demo logins shown on the sign-in page, and account changes blocked so
visitors can't lock or take over the shared demo users. The free service sleeps when
nobody uses it (first visit then takes about a minute) and resets to fresh demo data
on restart. Never put real patient data on it: Render has no UAE region.

A `Dockerfile` is included for other hosts (Railway, Fly.io, or a UAE cloud region).

## Production

```bash
export HMS_ENV=production HMS_SEED_DEMO_DATA=0 HMS_SECRET_KEY=<32+ random chars>
export HMS_DATABASE_URL=postgresql://hms:<password>@<host>:5432/hms
export HMS_BACKUP_KEY=$(flask --app run backup-key) HMS_MFA_REQUIRED_ROLES=admin,doctor,billing
flask --app run check-config
flask --app run migrate
flask --app run create-admin <username>
gunicorn -w 4 -b 127.0.0.1:8000 run:app
```

The app refuses to start in production with a weak secret key or demo data.
Full checklist: [docs/SECURITY_AND_OPERATIONS.md](docs/SECURITY_AND_OPERATIONS.md).

| Command (`flask --app run ...`) | Purpose |
|---|---|
| `migrate` | Create or upgrade the database schema |
| `create-admin <user>` | Create an administrator |
| `check-config` | Production-readiness warnings |
| `backup-key` / `backup` / `verify-backup <file>` / `restore <file> --target ...` | Encrypted backups |
| `send-reminders [--date YYYY-MM-DD]` | WhatsApp appointment reminders (run daily) |

## Tests

```bash
pip install -r requirements-dev.txt
pytest -q                                                        # SQLite
HMS_TEST_DATABASE_URL=postgresql://user@localhost/hms_test pytest  # PostgreSQL (database is wiped)
```

## API overview

All endpoints are under `/api`. Staff endpoints need `Authorization: Bearer <token>`
from `POST /api/auth/login`.

| Area | Endpoints |
|---|---|
| Auth | `POST /auth/login`, `POST /auth/login/mfa`, `POST /auth/logout`, `GET /auth/me`, `POST /auth/password`, `POST /auth/mfa/setup`, `POST /auth/mfa/enable`, `POST /auth/mfa/disable` |
| Admin | `GET/POST /auth/users`, `POST /auth/users/<id>/unlock`, `.../reset-password`, `.../reset-mfa`, `.../deactivate`, `GET /auth/audit` |
| WhatsApp | `GET/POST /webhooks/whatsapp` (Meta), `GET /whatsapp/status`, `GET /whatsapp/conversations`, `GET /whatsapp/conversations/<wa_id>`, `POST .../reply`, `POST .../resolve`, `POST /whatsapp/reminders` |
| Patients | `GET/POST /patients`, `GET /patients/lookup`, `GET/PATCH /patients/<id>`, `GET/POST /patients/<id>/encounters` |
| Staff | `GET/POST /departments`, `GET/POST /staff`, `GET/PATCH /staff/<id>`, `GET /staff/<id>/schedule`, `GET /staff/license-alerts` |
| Appointments | `GET/POST /appointments`, `GET /appointments/slots`, `GET /appointments/<id>`, `POST /appointments/<id>/status`, `POST /appointments/<id>/reschedule` |
| Billing | `GET/POST /billing/services`, `GET/POST /billing/insurers`, `GET/POST /billing/invoices`, `GET /billing/invoices/<id>`, `POST .../payments`, `POST .../void`, `GET .../claim-check`, `POST .../claim`, `POST .../claim-result` |
| Pharmacy | `GET/POST /pharmacy/medicines`, `POST /pharmacy/medicines/<id>/stock`, `GET/POST /pharmacy/medicines/<id>/batches`, `GET /pharmacy/expiry`, `GET /pharmacy/schedule-register`, `GET /pharmacy/forecast`, `POST /pharmacy/check`, `GET/POST /pharmacy/prescriptions`, `POST /pharmacy/prescriptions/<id>/dispense` |
| Beds | `GET/POST /wards`, `GET /beds`, `GET /beds/suggest`, `POST /beds/<id>/status`, `GET /beds/occupancy`, `GET/POST /admissions`, `POST /admissions/<id>/transfer`, `POST /admissions/<id>/discharge` |
| IPD billing | `GET/POST /admissions/<id>/charges`, `GET/POST /admissions/<id>/deposits`, `GET /admissions/<id>/interim-bill`, `POST /admissions/<id>/payer`, `POST /admissions/<id>/package`, `GET/POST /admissions/<id>/preauths`, `POST /preauths/<id>/decision`, `GET /preauths`, `GET/POST /packages` |
| OPD queue | `POST /opd/tokens`, `GET /opd/queue`, `POST /opd/call-next`, `POST /opd/tokens/<id>/status`, `POST /appointments/<id>/check-in`, `GET /public/queue` (public), page `/queue` |
| Lab | `GET/POST /lab/tests`, `GET/POST /lab/orders`, `GET /lab/orders/<id>`, `POST .../collect`, `POST .../results`, `POST .../verify`, `POST .../cancel` |
| MLC | `POST /admissions/<id>/mlc`, `POST /encounters/<id>/mlc`, `GET /mlc-register` |
| Printing | `POST /print-ticket` → page `/print/<kind>/<id>?t=...` (bill, interim, prescription, discharge, lab, token) |
| AI | `POST /ai/receptionist` (public), `POST /ai/triage` (public), `POST /ai/ask` (public), `GET /ai/kb/search`, `GET/POST/DELETE /ai/kb/documents`, `POST /ai/icd10`, `POST /ai/drug-check`, `GET /ai/no-show/<id>`, `GET /dashboard` |

### Example: chat with the receptionist

```bash
curl -s localhost:5000/api/ai/receptionist -H 'Content-Type: application/json' \
  -d '{"message":"I want to book an appointment"}'
# -> {"session_id":"...","reply":"Sure. Please share your Emirates ID ..."}
# send the next message with the same session_id
```

## Project layout

```
hms/
  __init__.py        app factory
  config.py          settings (facility, regulator, TRN, hours)
  schema.sql         base database schema
  migrations.py      versioned schema changes
  db.py              SQLite / PostgreSQL access layer
  auth.py            login, two-step login, roles, audit log
  security.py        TOTP, password policy, rate limiting, encryption
  backup.py cli.py   encrypted backups and admin commands
  integrations/      WhatsApp Cloud API channel, SMS gateway (DLT)
  ipd.py             deposits, running charges, interim bill, pre-auth, packages, MLC
  market.py india.py market profiles (UAE / India), ABHA, Aadhaar, GST helpers
  services.py        shared business logic
  uae.py             Emirates ID, phone, VAT, AED helpers
  seed.py seed_in.py seed_workflow.py   demo data (UAE, India, workflow modules)
  api/               REST blueprints (patients, staff, appointments, billing, pharmacy, beds, ipd, queue, lab, printing, ai)
  ai/                triage, scheduler, noshow, rag, receptionist, clinical
  templates/ static/ staff console, chat UI, waiting-room display, print templates
knowledge/           Markdown knowledge base for RAG (edit to match your hospital)
knowledge_in/        India knowledge base (English, Hindi, Marathi, Arabic)
docs/               UAE readiness, WhatsApp setup, security & operations
tests/
```

## Customising the AI

* **Knowledge base:** edit the files in `knowledge/` (one `#` heading per topic) or
  `POST /api/ai/kb/documents`. Changes are used straight away.
* **Triage rules:** `hms/ai/triage.py` — have your medical director review them.
* **Drug interactions and allergies:** `hms/ai/clinical.py`.
* **No-show model:** `hms/ai/noshow.py`; `fit_from_history()` re-trains the
  coefficients on your own appointment history.

## Important

Triage and drug-safety outputs are decision support, not diagnoses. A licensed
clinician must review them. See `docs/UAE_MARKET_READINESS.md` for what is
still needed before going live in Dubai: UAE hosting, NABIDH and eClaimLink
integration, and a penetration test.

## Keeping the free demo sites awake

Render's free plan puts a site to sleep after 15 minutes without visitors; the first visit then
waits about a minute (and can show a 502). `.github/workflows/keep-awake.yml` pings the demo
sites every 10 minutes during working hours only — India 09:00-21:00 IST, UAE 09:00-18:00 Dubai —
to stay inside the free plan's 750 hours per month. Outside those hours the first visit wakes
the site. For an always-on site, move it to a paid Render plan and delete that workflow.

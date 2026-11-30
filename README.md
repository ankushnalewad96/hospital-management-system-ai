# AI Hospital Management System — UAE Edition

An AI-powered hospital management system for clinics and hospitals in Dubai and
the wider UAE. It runs with **Flask + SQLite**, needs **no external AI API keys**,
and works in **English and Arabic**.

## Features

| Module | What it does |
|---|---|
| **Patients** | Registration with Emirates ID validation, UAE phone normalisation, Arabic names, allergies, insurance, NABIDH consent, encounters with ICD-10 suggestions |
| **Doctors & staff** | Departments (EN/AR), DHA licence numbers and expiry alerts, languages spoken, shifts and working days |
| **Appointments** | Smart slot finder, auto-assigns a doctor, prevents double-booking, reschedule/cancel, no-show risk on every booking |
| **Billing** | AED tax invoices, VAT (0% for treatment and preventive care, 5% for cosmetic and unregistered items), insurer co-pay split, payments, insurance claim pre-check and claim lifecycle |
| **Pharmacy** | Medicine stock, prescriptions with allergy and interaction checks (blocks unsafe ones without an override reason), dispensing with automatic invoice, reorder and expiry forecast |
| **Beds & admissions** | Wards with gender policy, AI bed allocation (ICU, maternity, pediatric, isolation), transfer, discharge with bed-day billing, 24-hour occupancy forecast |
| **AI Receptionist** | Bilingual chat that detects emergencies (directs to 998), triages symptoms, identifies patients by Emirates ID, mobile or MRN, registers new patients, books, lists and cancels appointments, and answers FAQs |
| **RAG knowledge base** | BM25 search over `knowledge/*.md` plus documents added through the API. Answers are taken word-for-word from your documents and cite the source, so the bot cannot make up policies |
| **Security** | Token auth, 6 roles, audit log of every patient-record access, security headers |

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

Set `HMS_SEED_DEMO_DATA=0` for a clean production database. Copy `.env.example`
to `.env` to configure the facility name, licence number, TRN and regulator.

## Tests

```bash
pip install pytest
pytest -q
```

## API overview

All endpoints are under `/api`. Staff endpoints need `Authorization: Bearer <token>`
from `POST /api/auth/login`.

| Area | Endpoints |
|---|---|
| Auth | `POST /auth/login`, `POST /auth/logout`, `GET /auth/me`, `POST /auth/users`, `GET /auth/audit` |
| Patients | `GET/POST /patients`, `GET /patients/lookup`, `GET/PATCH /patients/<id>`, `GET/POST /patients/<id>/encounters` |
| Staff | `GET/POST /departments`, `GET/POST /staff`, `GET/PATCH /staff/<id>`, `GET /staff/<id>/schedule`, `GET /staff/license-alerts` |
| Appointments | `GET/POST /appointments`, `GET /appointments/slots`, `GET /appointments/<id>`, `POST /appointments/<id>/status`, `POST /appointments/<id>/reschedule` |
| Billing | `GET/POST /billing/services`, `GET/POST /billing/insurers`, `GET/POST /billing/invoices`, `GET /billing/invoices/<id>`, `POST .../payments`, `POST .../void`, `GET .../claim-check`, `POST .../claim`, `POST .../claim-result` |
| Pharmacy | `GET/POST /pharmacy/medicines`, `POST /pharmacy/medicines/<id>/stock`, `GET /pharmacy/forecast`, `POST /pharmacy/check`, `GET/POST /pharmacy/prescriptions`, `POST /pharmacy/prescriptions/<id>/dispense` |
| Beds | `GET/POST /wards`, `GET /beds`, `GET /beds/suggest`, `POST /beds/<id>/status`, `GET /beds/occupancy`, `GET/POST /admissions`, `POST /admissions/<id>/transfer`, `POST /admissions/<id>/discharge` |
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
  schema.sql         database schema
  db.py              SQLite helpers
  auth.py            tokens, roles, audit log
  services.py        shared business logic
  uae.py             Emirates ID, phone, VAT, AED helpers
  seed.py            demo data
  api/               REST blueprints (patients, staff, appointments, billing, pharmacy, beds, ai)
  ai/                triage, scheduler, noshow, rag, receptionist, clinical
  templates/ static/ staff console and chat UI
knowledge/           Markdown knowledge base for RAG (edit to match your hospital)
docs/UAE_MARKET_READINESS.md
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
integration, and security hardening.

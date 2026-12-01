# UAE / Dubai Market Readiness

This document maps what the product already does for the UAE market and what a
hospital buyer in Dubai will still ask for before go-live. It is a product
checklist, **not legal advice** — confirm requirements with DHA and a UAE
healthcare lawyer before signing customers.

## 1. Regulators and health information exchanges

| Emirate | Regulator | Health information exchange | Claims platform |
|---|---|---|---|
| Dubai | Dubai Health Authority (DHA) | NABIDH | eClaimLink |
| Abu Dhabi | Department of Health (DOH) | Malaffi | Shafafiya |
| Northern Emirates | Ministry of Health and Prevention (MOHAP) | Riayati | MOHAP e-Claims |

Configure with `HMS_REGULATOR=DHA|DOH|MOHAP` (see `hms/config.py`).
`hms/uae.py` maps each regulator to its exchange.

## 2. Already built in

| Requirement | Where |
|---|---|
| Emirates ID capture and checksum validation (784-YYYY-NNNNNNN-C) | `hms/uae.py` |
| UAE phone normalisation to +971 | `hms/uae.py` |
| Arabic + English UI with right-to-left layout | `templates/`, `ai/receptionist.py` |
| Arabic patient names, bilingual department names | `schema.sql` |
| AED currency, 5% VAT with zero-rating for treatment/preventive care and MOHAP-registered medicines | `uae.py`, `services.py` |
| Tax invoice fields (subtotal, VAT per line, TRN in config) | `invoices`, `invoice_items` |
| Insurance co-pay split, prior-auth threshold, claim pre-check before submission | `ai/clinical.py`, `api/billing.py` |
| ICD-10-CM diagnosis coding hints; CPT service codes; Dubai Drug Code field on medicines | `ai/clinical.py`, seed data |
| Professional licence number and expiry for clinicians, with expiry alerts | `staff`, `/api/staff/license-alerts` |
| Patient consent flag for HIE sharing (`hie_consent`) | `patients` |
| Role-based access control and audit trail of every patient-record access | `auth.py`, `audit_log` |
| Gender-specific wards (male / female / mixed) | `wards.gender_policy` |
| Emergency number 998 in all patient-facing flows | `ai/triage.py`, `ai/receptionist.py` |
| WhatsApp booking, staff inbox and reminders (with opt-out) | `integrations/whatsapp.py`, `docs/WHATSAPP_SETUP.md` |
| PostgreSQL support with versioned migrations | `db.py`, `migrations.py` |
| Two-step login, password policy/expiry, lockout, idle sign-out, hashed tokens, rate limiting | `auth.py`, `security.py` |
| Encrypted, checksummed backups with verify and restore | `backup.py`, `docs/SECURITY_AND_OPERATIONS.md` |
| Refuses to start in production with unsafe settings | `cli.py::production_problems` |
| Saturday clinics, configurable working week | `staff.working_days` |

## 3. Needed before selling to a DHA-licensed facility

1. **Hosting inside the UAE.** Federal Law No. 2 of 2019 (ICT in Health Fields)
   restricts storing or transferring health data outside the UAE except where
   regulations allow. Deploy on a UAE cloud region and keep backups in-country.
2. **NABIDH integration and onboarding.** NABIDH exchanges structured clinical
   messages and has its own onboarding, interoperability standards and
   conformance process run by DHA. Build the message feed to DHA's current
   specification (check the NABIDH Policies & Standards on dha.gov.ae) and
   complete onboarding for each customer.
3. **eClaimLink integration.** Replace the stub in
   `api/billing.py::submit_claim` with eClaimLink XML submission, remittance
   download and the full DHA code sets (ICD-10-CM, CPT, HCPCS, Dubai Drug Code,
   Dubai Service List). Inpatient claims also need DRG grouping.
4. **Record retention.** The ICT Health Law requires keeping health records for
   at least 25 years after the patient's last interaction. Do not hard-delete
   clinical data; add archival.
5. **Security sign-off.** PostgreSQL, two-step login, password rotation,
   lockout and encrypted backups are built in. Still needed: HTTPS and disk
   encryption at the hosting provider, centralised monitoring, and an
   independent penetration test. Align with DHA's NABIDH Information Security
   Standards.
6. **Clinical safety sign-off.** The triage and drug-interaction rules are
   decision support. Have the customer's medical director review and extend
   the rule tables (`ai/triage.py`, `ai/clinical.py`) and document approval.
7. **Arabic review.** Have a native Arabic speaker review all patient-facing text.
8. **WhatsApp go-live.** The integration is built; each customer needs their
   own Meta Business verification, phone number, and approved reminder
   template (see `docs/WHATSAPP_SETUP.md`).
9. **Full drug database.** Load the DHA/MOHAP drug list into `medicines` instead
   of the demo data.

## 4. Sales positioning for Dubai

* **Front-desk automation:** bilingual AI receptionist books, cancels and
  answers FAQs 24/7 on the website and WhatsApp — fewer calls to reception.
* **Revenue protection:** claim pre-checks catch missing Emirates ID, expired
  policies, missing ICD-10 codes and prior-auth needs before submission.
* **Fewer no-shows:** every booking gets a no-show risk score with suggested
  reminder actions.
* **Patient safety:** allergy and interaction checks block risky prescriptions
  unless the doctor records an override reason.
* **Operations:** bed-occupancy forecast, pharmacy reorder forecast,
  licence-expiry alerts.
* **No external AI dependency:** all AI runs on the customer's server, which
  keeps patient data in the UAE.

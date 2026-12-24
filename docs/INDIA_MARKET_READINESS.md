# India Market Readiness

Run the system for Indian hospitals with `HMS_MARKET=IN`. This is a product
checklist, **not legal or tax advice**: confirm GST with a chartered accountant
and data-protection duties with a lawyer before signing customers.

## 1. What changes with `HMS_MARKET=IN`

| Area | UAE (`AE`) | India (`IN`) |
|---|---|---|
| Currency | AED | INR (₹), Indian number format |
| Tax | VAT 5% / 0% | GST: see section 2; invoices split CGST + SGST and show the GSTIN |
| Patient ID | Emirates ID (checksum) | ABHA number (14 digits) + ABHA address (`name@abdm`) |
| National ID card | — | Aadhaar validated (Verhoeff checksum), **only last 4 digits stored** |
| Phone | +971 | +91 (10-digit mobiles starting 6–9) |
| Emergency | 998 | 108 (ambulance) / 112 |
| Languages | English, Arabic | English, Hindi, Marathi, Arabic (for Gulf patients) |
| AI triage | English, Arabic | + Hindi (Devanagari), Hinglish ("seene mein dard") and Marathi ("छातीत दुखत"), fever in °F, MLC suggestion |
| Diagnosis codes | ICD-10-CM | WHO ICD-10 |
| Insurance checks | eClaimLink-style | PM-JAY beneficiary ID, TPA policy number, cashless pre-authorisation, ABHA for NHCX |
| Regions | Emirates | States and union territories |
| Knowledge base | `knowledge/` | `knowledge_in/` (English, Hindi, Marathi, Arabic) |
| Medicine pricing | unit price + VAT | MRP (GST-inclusive) per batch, HSN 3004, batch no. on the bill |
| Demo hospital | Al Noor (Dubai) | Sanjeevani (Pune): Indian doctors, PM-JAY / CGHS / TPA, INR prices |

Operator settings: `HMS_MARKET=IN`, `HMS_FACILITY_NAME`, `HMS_FACILITY_ADDRESS`,
`HMS_FACILITY_PHONE`, `HMS_GSTIN`, `HMS_PHARMACY_DRUG_LICENSE`, `HMS_UPI_VPA`,
`HMS_REGULATOR`. Unset values come from the market profile (`hms/market.py`).

## 1a. Indian hospital workflow (built in)

| Workflow | What it does | Where |
|---|---|---|
| **OPD token queue** | Token per department per day (`IM-012`); seniors 60+, pregnant, disabled and emergencies called first; wait estimate; call-next; check-in from an appointment issues a token; 80 mm token slip; SMS with the token | Console → OPD Queue · `/api/opd/*` |
| **"Now serving" display** | Public TV page, token numbers only (no names), Hindi/English, voice call-out in en-IN and hi-IN | `/queue?department=IM` |
| **UPI payments** | `upi`, `net_banking`, `cheque` methods; UTR / reference required; `upi://pay` link for the amount due when `HMS_UPI_VPA` is set | billing and deposits |
| **Advance deposits** | Deposits and refunds per admission; deposits applied to the final bill at discharge; refund due shown | Console → IPD Billing |
| **Running charges & interim bill** | Services, medicines (pharmacy) and lab tests post to the admission as they happen; interim bill any time (bed days + charges + GST − deposits) with alerts | `/api/admissions/<id>/interim-bill` |
| **Cashless pre-authorisation** | Initial → enhancement → final approval stages; insurer share capped at the approved amount; "bill exceeds approval" alert | `/api/admissions/<id>/preauths`, `/api/preauths/<id>/decision` |
| **Packages (PM-JAY / hospital)** | Package price replaces itemised billing; extra days beyond the package are billed | `/api/packages` |
| **Pharmacy batches** | Goods receipt by batch, expiry, MRP; FEFO dispensing (never expired stock); expiry report; batch-wise stock adjustments | Console → Batches & Register |
| **Schedule H1 / X register** | Every H1/X dispensing logged with patient name & address, prescriber and registration number, batch, quantity | `/api/pharmacy/schedule-register` |
| **Prescriptions, Indian style** | Dose pattern `1-0-1` with before/after food; quantity worked out from pattern × days; printed in English + Hindi (or Marathi) | `/api/pharmacy/prescriptions` |
| **Lab & radiology** | Test master, orders (OPD: invoice; IPD: running bill), sample ID, results with H/L and critical flags, pathologist verification, SMS when ready | Console → Lab · `/api/lab/*` |
| **Printing** | GST tax invoice (GSTIN, HSN/SAC, CGST/SGST table, amount in words in lakh/crore, drug licence), interim bill, prescription, discharge summary, lab report, token slip; one-time 60-second print links | `/api/print-ticket` → `/print/<kind>/<id>` |
| **Medico-legal cases (MLC)** | MLC flag and number on OPD/ER encounters and admissions, police station; triage suggests MLC for accidents, assault, burns, poisoning/snake bite and self-harm; MLC register | `/api/mlc-register` |
| **SMS** | Token, reminder, lab-ready and bill templates (English, Hindi, Marathi); TRAI DLT entity and template IDs; `log` or `http` gateway; patient opt-out | `hms/integrations/sms.py` |

**SMS go-live:** register the hospital on a DLT portal (Jio, Airtel, Vi or BSNL),
get a 6-letter sender header, and register each template in `hms/integrations/sms.py`
exactly as written (Hindi/Marathi as Unicode templates). Then set
`HMS_SMS_ENABLED=1`, `HMS_SMS_PROVIDER=http`, `HMS_SMS_HTTP_URL`, `HMS_SMS_API_KEY`,
`HMS_SMS_SENDER_ID`, `HMS_SMS_DLT_ENTITY_ID` and `HMS_SMS_DLT_TEMPLATES`
(JSON of template name → DLT template ID). Adapt `_http_payload` to your gateway.

**Other Indian languages** (Tamil, Telugu, Kannada, Gujarati, Bengali…) follow the
Marathi pattern (receptionist templates, triage keywords, FAQ file, SMS templates),
but each needs a native speaker to write and check the text before use.

## 2. GST rules built in (GST 2.0 rates, from 22 Sep 2025)

| Item | GST | Where |
|---|---|---|
| Consultations, diagnostics, treatment by a clinical establishment | Exempt | service category `exempt` |
| Room rent above ₹5,000/day per patient (not ICU/CCU/ICCU/NICU) | 5%, no ITC | automatic at discharge |
| Room rent up to ₹5,000/day, and all ICU rooms | Exempt | automatic |
| Most medicines | 5% | `medicines.tax_rate` |
| Specified life-saving drugs | 0% | `medicines.tax_rate = 0` |
| Cosmetic / non-treatment services | 18% | service category `standard` |

Set `tax_rate` on any service or medicine to override the default.

## 3. Needed before selling to Indian hospitals

1. **ABDM certification (M1 → M2 → M3).** Integrate with the ABDM sandbox
   (sandbox.abdm.gov.in): M1 = create/verify ABHA at registration, M2 = link
   records to ABHA in FHIR format with consent (become a Health Information
   Provider), M3 = fetch records from other facilities with consent. Hospitals
   increasingly expect at least M1/M2; the DHIS scheme pays incentives for
   linked records.
2. **Register the facility and doctors** in the Health Facility Registry (HFR)
   and Healthcare Professionals Registry (HPR).
3. **NHCX for cashless claims.** All insurers are on the National Health Claims
   Exchange; hospital adoption is growing (not legally mandatory in 2026).
   Replace the claim stub in `api/billing.py` with NHCX (FHIR-based) messages.
   PM-JAY hospitals also use the NHA's own transaction system.
4. **DPDP Act 2023 + DPDP Rules 2025.** Most obligations apply from
   **13 May 2027**: consent notices, breach reporting, data-principal rights
   (access, correction, erasure, grievance), retention limits, security
   safeguards. Cross-border transfer is allowed except to countries the
   government restricts, but hospitals usually still prefer Indian data centres.
5. **Aadhaar.** Never store full Aadhaar numbers outside an Aadhaar Data Vault.
   The system already keeps only the last 4 digits; keep it that way.
6. **Clinical Establishments Act / state rules** (e.g. Maharashtra Nursing Homes
   Act): display of rates, record retention, and NABH standards for accredited
   hospitals.
7. **Telemedicine Practice Guidelines** for video consultations.
8. **Clinical sign-off** of the Hindi/Hinglish/Marathi triage rules by a doctor.
9. **Drug licences and pharmacy rules.** Retail/hospital pharmacy licences (Forms 20/21),
   a registered pharmacist on duty, and the Schedule H1 register kept for 3 years.
10. **PM-JAY package codes and rates** come from the NHA's Health Benefit Package
    master for your state; the demo packages use fictional codes and rates.
11. **MLC procedure** follows state police rules: the system records the flag and
    number, but police intimation itself is done by the hospital.

## 4. How to sell it in India

* **Hindi + Hinglish WhatsApp receptionist** for OPD booking: most patients
  message in Hinglish, which generic chatbots handle poorly.
* **Correct GST bills by default**, including the ₹5,000 room-rent rule that
  many small hospitals get wrong.
* **PM-JAY / TPA pre-checks** that catch missing beneficiary IDs, expired
  policies and missing diagnosis codes before claims are rejected.
* **Arabic for Gulf patients**: international patient desks can answer Arabic
  enquiries on WhatsApp 24/7 (medical visa letters, cost estimates).
* **Aadhaar-safe by design**: a strong answer when hospitals ask about privacy.
* **Works the way Indian hospitals already work**: tokens and a TV display in OPD,
  advance deposits and interim bills in IPD, cashless pre-auth stages, PM-JAY
  packages, MRP batches with an H1 register, 1-0-1 prescriptions in Hindi or Marathi.

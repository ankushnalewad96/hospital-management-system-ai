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
| Languages | English, Arabic | English, Hindi, Arabic (for Gulf patients) |
| AI triage | English, Arabic | + Hindi (Devanagari) and Hinglish ("seene mein dard"), fever in °F |
| Diagnosis codes | ICD-10-CM | WHO ICD-10 |
| Insurance checks | eClaimLink-style | PM-JAY beneficiary ID, TPA policy number, cashless pre-authorisation, ABHA for NHCX |
| Regions | Emirates | States and union territories |
| Knowledge base | `knowledge/` | `knowledge_in/` (English, Hindi, Arabic) |
| Demo hospital | Al Noor (Dubai) | Sanjeevani (Pune): Indian doctors, PM-JAY / CGHS / TPA, INR prices |

Operator settings: `HMS_MARKET=IN`, `HMS_FACILITY_NAME`, `HMS_GSTIN`,
`HMS_REGULATOR`. Unset values come from the market profile (`hms/market.py`).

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
8. **Clinical sign-off** of the Hindi/Hinglish triage rules by a doctor.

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

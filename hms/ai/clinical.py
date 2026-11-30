"""Clinical & operational intelligence: ICD-10 coding hints, drug-safety checks,
insurance claim pre-validation, bed allocation and stock forecasting."""
import re
from datetime import datetime, timedelta

# ---------------------------------------------------------------- ICD-10-CM
ICD10_HINTS = [
    (["hypertension", "high blood pressure"], "I10", "Essential (primary) hypertension"),
    (["type 2 diabetes", "diabetes mellitus type 2", "t2dm", "diabetes"], "E11.9", "Type 2 diabetes mellitus without complications"),
    (["upper respiratory", "urti", "common cold", "cold"], "J06.9", "Acute upper respiratory infection, unspecified"),
    (["influenza", "flu"], "J11.1", "Influenza with other respiratory manifestations"),
    (["pharyngitis", "sore throat"], "J02.9", "Acute pharyngitis, unspecified"),
    (["tonsillitis"], "J03.90", "Acute tonsillitis, unspecified"),
    (["asthma"], "J45.909", "Unspecified asthma, uncomplicated"),
    (["pneumonia"], "J18.9", "Pneumonia, unspecified organism"),
    (["gastroenteritis", "diarrhea", "diarrhoea"], "A09", "Infectious gastroenteritis and colitis, unspecified"),
    (["gerd", "reflux", "heartburn"], "K21.9", "Gastro-esophageal reflux disease without esophagitis"),
    (["urinary tract infection", "uti"], "N39.0", "Urinary tract infection, site not specified"),
    (["low back pain", "back pain"], "M54.50", "Low back pain, unspecified"),
    (["migraine"], "G43.909", "Migraine, unspecified, not intractable"),
    (["headache"], "R51.9", "Headache, unspecified"),
    (["fever"], "R50.9", "Fever, unspecified"),
    (["chest pain"], "R07.9", "Chest pain, unspecified"),
    (["vitamin d deficiency"], "E55.9", "Vitamin D deficiency, unspecified"),
    (["iron deficiency anemia", "anaemia", "anemia"], "D50.9", "Iron deficiency anemia, unspecified"),
    (["hyperlipidemia", "high cholesterol", "dyslipidemia"], "E78.5", "Hyperlipidemia, unspecified"),
    (["hypothyroidism"], "E03.9", "Hypothyroidism, unspecified"),
    (["acne"], "L70.0", "Acne vulgaris"),
    (["eczema", "atopic dermatitis"], "L20.9", "Atopic dermatitis, unspecified"),
    (["otitis media", "ear infection"], "H66.90", "Otitis media, unspecified"),
    (["conjunctivitis", "pink eye"], "H10.9", "Unspecified conjunctivitis"),
    (["anxiety"], "F41.9", "Anxiety disorder, unspecified"),
    (["depression"], "F32.A", "Depression, unspecified"),
    (["pregnancy", "antenatal"], "Z34.90", "Encounter for supervision of normal pregnancy, unspecified"),
    (["dental caries", "tooth decay"], "K02.9", "Dental caries, unspecified"),
    (["sprain ankle", "ankle sprain"], "S93.409A", "Sprain of unspecified ligament of ankle, initial encounter"),
    (["general check", "routine check", "checkup", "check-up"], "Z00.00", "General adult medical examination without abnormal findings"),
]


def suggest_icd10(text, limit=5):
    t = (text or "").lower()
    out, seen = [], set()
    for keywords, code, desc in ICD10_HINTS:
        for kw in keywords:
            if re.search(r"(?<![a-z])" + re.escape(kw) + r"(?![a-z])", t):
                if code not in seen:
                    out.append({"code": code, "description": desc, "matched": kw})
                    seen.add(code)
                break
    # More specific (longer) matches first
    out.sort(key=lambda x: -len(x["matched"]))
    return out[:limit]


# ---------------------------------------------------------------- Drug safety
INTERACTIONS = [
    ({"warfarin"}, {"aspirin", "ibuprofen", "diclofenac", "naproxen"}, "major", "Increased bleeding risk"),
    ({"warfarin"}, {"clarithromycin", "metronidazole", "fluconazole"}, "major", "Raised INR - monitor closely"),
    ({"sildenafil", "tadalafil"}, {"nitroglycerin", "isosorbide mononitrate", "isosorbide dinitrate"}, "contraindicated", "Severe hypotension"),
    ({"simvastatin", "atorvastatin"}, {"clarithromycin", "erythromycin"}, "major", "Rhabdomyolysis risk"),
    ({"sertraline", "fluoxetine", "escitalopram"}, {"tramadol"}, "major", "Serotonin syndrome / seizure risk"),
    ({"lisinopril", "enalapril", "ramipril"}, {"spironolactone", "potassium chloride"}, "major", "Hyperkalaemia risk"),
    ({"methotrexate"}, {"trimethoprim", "sulfamethoxazole/trimethoprim"}, "major", "Bone-marrow toxicity"),
    ({"clopidogrel"}, {"omeprazole", "esomeprazole"}, "moderate", "Reduced antiplatelet effect"),
    ({"metformin"}, {"iodinated contrast"}, "moderate", "Lactic acidosis risk - hold metformin"),
    ({"ibuprofen", "diclofenac", "naproxen"}, {"aspirin"}, "moderate", "GI bleeding risk; reduced cardioprotection"),
]
ALLERGY_CLASSES = {
    "penicillin": {"amoxicillin", "amoxicillin/clavulanate", "penicillin v", "ampicillin", "flucloxacillin", "piperacillin"},
    "sulfa": {"sulfamethoxazole/trimethoprim", "sulfasalazine"},
    "nsaid": {"ibuprofen", "diclofenac", "naproxen", "aspirin", "mefenamic acid"},
    "cephalosporin": {"cefuroxime", "ceftriaxone", "cephalexin", "cefixime"},
}


def check_prescription(generics, allergies="", current_meds=()):
    """Return warnings for a list of generic names."""
    gens = [g.lower().strip() for g in generics if g]
    all_meds = set(gens) | {m.lower().strip() for m in current_meds if m}
    warnings = []
    for a_set, b_set, severity, msg in INTERACTIONS:
        a_hit, b_hit = a_set & all_meds, b_set & all_meds
        if a_hit and b_hit and (a_hit | b_hit) & set(gens):
            warnings.append({"type": "interaction", "severity": severity,
                             "drugs": sorted(a_hit | b_hit), "message": msg})
    allergy_text = (allergies or "").lower()
    for cls, members in ALLERGY_CLASSES.items():
        if cls in allergy_text:
            hits = members & set(gens)
            if hits:
                warnings.append({"type": "allergy", "severity": "contraindicated",
                                 "drugs": sorted(hits), "message": f"Patient allergic to {cls}"})
    for g in set(gens):
        if g in allergy_text:
            warnings.append({"type": "allergy", "severity": "contraindicated", "drugs": [g],
                             "message": f"Patient allergic to {g}"})
    dupes = {g for g in gens if gens.count(g) > 1}
    for d in dupes:
        warnings.append({"type": "duplicate", "severity": "moderate", "drugs": [d], "message": "Duplicate therapy"})
    return warnings


# ---------------------------------------------------------------- Claims
def precheck_claim(invoice, patient, insurer, items):
    """Validate an insurance claim before submission (eClaimLink-style rejections
    are expensive; catch the common ones up-front)."""
    issues = []
    if not insurer:
        return {"ready": False, "issues": [{"field": "insurer", "message": "No insurer on invoice (self-pay)"}]}
    if not patient.get("emirates_id"):
        issues.append({"field": "emirates_id", "message": "Emirates ID required for claim submission"})
    if not patient.get("insurance_member_id"):
        issues.append({"field": "insurance_member_id", "message": "Insurance member/card number missing"})
    exp = patient.get("insurance_expiry")
    if exp and exp < datetime.now().date().isoformat():
        issues.append({"field": "insurance_expiry", "message": f"Insurance policy expired on {exp}"})
    if not invoice.get("icd10_codes"):
        issues.append({"field": "icd10_codes", "message": "At least one ICD-10-CM diagnosis code required"})
    if not items:
        issues.append({"field": "items", "message": "Claim has no activities"})
    for it in items:
        if it["item_type"] == "service" and not it.get("code"):
            issues.append({"field": "items", "message": f"Missing CPT/service code for '{it['description']}'"})
    if insurer and invoice["total"] > (insurer.get("requires_preauth_over") or 1e12):
        issues.append({"field": "prior_authorization", "severity": "warning",
                       "message": f"Total exceeds AED {insurer['requires_preauth_over']:.0f}; prior authorisation likely required"})
    blocking = [i for i in issues if i.get("severity") != "warning"]
    return {"ready": not blocking, "issues": issues}


# ---------------------------------------------------------------- Beds
def suggest_ward_type(age=None, triage_level=None, reason="", pregnant=False, infectious=False):
    r = (reason or "").lower()
    if infectious or any(k in r for k in ("tuberculosis", "tb ", "measles", "chickenpox", "isolation")):
        return "isolation"
    if (triage_level is not None and triage_level <= 1) or any(k in r for k in ("icu", "ventilat", "sepsis", "intensive")):
        return "icu"
    if pregnant or any(k in r for k in ("delivery", "labour", "labor", "c-section", "maternity")):
        return "maternity"
    if age is not None and age < 14:
        return "pediatric"
    return "general"


# ---------------------------------------------------------------- Pharmacy stock
def forecast_stock(medicine, movements, horizon_days=14, lead_time_days=3):
    """Moving-average demand forecast -> days of cover and suggested reorder qty."""
    since = datetime.now() - timedelta(days=30)
    used = sum(-m["change"] for m in movements
               if m["change"] < 0 and datetime.fromisoformat(m["ts"]) >= since)
    daily = used / 30.0
    stock = medicine["stock_qty"]
    cover = (stock / daily) if daily > 0 else None
    target = daily * (horizon_days + lead_time_days) + medicine["reorder_level"]
    reorder_qty = max(0, int(round(target - stock)))
    expiry_soon = bool(medicine.get("expiry_date") and
                       medicine["expiry_date"] <= (datetime.now() + timedelta(days=60)).date().isoformat())
    return {
        "medicine_id": medicine["id"], "name": medicine["name"], "stock_qty": stock,
        "avg_daily_use": round(daily, 2),
        "days_of_cover": None if cover is None else round(cover, 1),
        "suggested_reorder_qty": reorder_qty,
        "needs_reorder": stock <= medicine["reorder_level"] or (cover is not None and cover < horizon_days),
        "expiring_within_60_days": expiry_soon,
    }

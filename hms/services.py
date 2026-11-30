"""Business logic shared by the REST API and the AI receptionist."""
from datetime import date, datetime, timedelta

from flask import current_app

from . import db
from .ai import noshow, scheduler
from .auth import ApiError
from .uae import money, normalize_emirates_id, normalize_uae_phone, vat_rate_for

# ------------------------------------------------------------------ patients
PATIENT_FIELDS = (
    "first_name", "last_name", "full_name_ar", "gender", "dob", "emirates_id", "passport_no", "nationality",
    "phone", "email", "emirate", "address", "preferred_language", "blood_group", "allergies",
    "chronic_conditions", "insurer_id", "insurance_member_id", "insurance_expiry",
    "emergency_contact_name", "emergency_contact_phone", "hie_consent",
)


def age_of(dob):
    if not dob:
        return None
    try:
        b = date.fromisoformat(str(dob)[:10])
    except ValueError:
        return None
    t = date.today()
    return t.year - b.year - ((t.month, t.day) < (b.month, b.day))


def next_mrn():
    row = db.query("SELECT COUNT(*) AS n FROM patients", one=True)
    return f"MRN{datetime.now():%y}{row['n'] + 1:06d}"


def clean_patient(data, partial=False):
    out = {k: data[k] for k in PATIENT_FIELDS if k in data}
    if not partial:
        missing = [k for k in ("first_name", "last_name") if not out.get(k)]
        if not out.get("emirates_id") and not out.get("passport_no") and not out.get("phone"):
            missing.append("emirates_id|passport_no|phone")
        if missing:
            raise ApiError("Missing required fields", 422, {"missing": missing})
    if out.get("emirates_id"):
        eid = normalize_emirates_id(out["emirates_id"])
        if not eid:
            raise ApiError("Invalid Emirates ID (expected 784-YYYY-NNNNNNN-C with valid check digit)", 422)
        out["emirates_id"] = eid
    for f in ("phone", "emergency_contact_phone"):
        if out.get(f):
            p = normalize_uae_phone(out[f])
            if not p and not str(out[f]).startswith("+"):
                raise ApiError(f"Invalid {f}: use a UAE number or full international format", 422)
            out[f] = p or out[f]
    if out.get("gender") and out["gender"] not in ("M", "F"):
        raise ApiError("gender must be M or F", 422)
    if out.get("dob"):
        try:
            if date.fromisoformat(out["dob"]) > date.today():
                raise ApiError("dob cannot be in the future", 422)
        except ValueError:
            raise ApiError("dob must be YYYY-MM-DD", 422)
    if "hie_consent" in out:
        out["hie_consent"] = 1 if out["hie_consent"] in (1, True, "1", "true", "yes") else 0
    return out


def register_patient(data):
    clean = clean_patient(data)
    if clean.get("emirates_id") and db.query("SELECT id FROM patients WHERE emirates_id = ?", (clean["emirates_id"],), one=True):
        raise ApiError("A patient with this Emirates ID already exists", 409)
    clean["mrn"] = next_mrn()
    pid = db.insert("patients", clean)
    return db.query("SELECT * FROM patients WHERE id = ?", (pid,), one=True)


def find_patient(emirates_id=None, phone=None, mrn=None):
    if emirates_id:
        eid = normalize_emirates_id(emirates_id)
        if eid:
            p = db.query("SELECT * FROM patients WHERE emirates_id = ?", (eid,), one=True)
            if p:
                return p
    if mrn:
        p = db.query("SELECT * FROM patients WHERE mrn = ?", (mrn.upper(),), one=True)
        if p:
            return p
    if phone:
        ph = normalize_uae_phone(phone)
        if ph:
            return db.query("SELECT * FROM patients WHERE phone = ? ORDER BY id LIMIT 1", (ph,), one=True)
    return None


# ------------------------------------------------------------------ appointments
def no_show_risk_for(patient, start):
    hist = db.query(
        "SELECT COUNT(*) AS total, SUM(CASE WHEN status='no_show' THEN 1 ELSE 0 END) AS ns "
        "FROM appointments WHERE patient_id = ? AND status IN ('completed','no_show')",
        (patient["id"],), one=True)
    f = noshow.features(start, age=age_of(patient.get("dob")), prior_total=hist["total"] or 0,
                        prior_no_shows=hist["ns"] or 0, insured=bool(patient.get("insurer_id")))
    return noshow.predict(f)


def book_appointment(patient_id, doctor_id, start, reason=None, source="front_desk", triage_level=None,
                     duration_minutes=None):
    patient = db.query("SELECT * FROM patients WHERE id = ?", (patient_id,), one=True)
    if not patient:
        raise ApiError("Patient not found", 404)
    doctor = db.query("SELECT * FROM staff WHERE id = ? AND role = 'doctor' AND active = 1", (doctor_id,), one=True)
    if not doctor:
        raise ApiError("Doctor not found", 404)
    if isinstance(start, str):
        start = datetime.fromisoformat(start)
    if start < datetime.now() - timedelta(minutes=5):
        raise ApiError("Cannot book an appointment in the past", 422)
    end = start + timedelta(minutes=duration_minutes or current_app.config["SLOT_MINUTES"])
    if not scheduler.within_shift(doctor, start, end):
        raise ApiError("Requested time is outside the doctor's working hours", 409)
    if not scheduler.is_slot_free(doctor_id, start, end):
        raise ApiError("This slot is already booked", 409,
                       {"alternatives": scheduler.find_slots(doctor_id=doctor_id, start_from=start, limit=3)})
    clash = db.query(
        "SELECT id FROM appointments WHERE patient_id = ? AND status = 'booked' AND start_time < ? AND end_time > ?",
        (patient_id, end.isoformat(timespec="minutes"), start.isoformat(timespec="minutes")), one=True)
    if clash:
        raise ApiError("Patient already has an appointment at this time", 409)
    risk = no_show_risk_for(patient, start)
    aid = db.insert("appointments", {
        "patient_id": patient_id, "doctor_id": doctor_id, "department_id": doctor["department_id"],
        "start_time": start.isoformat(timespec="minutes"), "end_time": end.isoformat(timespec="minutes"),
        "reason": reason, "triage_level": triage_level, "no_show_risk": risk["probability"], "source": source,
    })
    appt = get_appointment(aid)
    appt["no_show"] = risk
    return appt


def get_appointment(aid):
    return db.query(
        "SELECT a.*, p.first_name || ' ' || p.last_name AS patient_name, p.mrn, s.full_name AS doctor_name, "
        "d.name_en AS department_name FROM appointments a JOIN patients p ON p.id = a.patient_id "
        "JOIN staff s ON s.id = a.doctor_id LEFT JOIN departments d ON d.id = a.department_id WHERE a.id = ?",
        (aid,), one=True)


ALLOWED_TRANSITIONS = {
    "booked": {"checked_in", "cancelled", "no_show"},
    "checked_in": {"completed", "cancelled"},
    "completed": set(), "cancelled": set(), "no_show": set(),
}


def set_appointment_status(aid, status):
    appt = db.query("SELECT * FROM appointments WHERE id = ?", (aid,), one=True)
    if not appt:
        raise ApiError("Appointment not found", 404)
    if status not in ALLOWED_TRANSITIONS.get(appt["status"], set()):
        raise ApiError(f"Cannot change status from {appt['status']} to {status}", 409)
    db.update("appointments", aid, {"status": status})
    return get_appointment(aid)


# ------------------------------------------------------------------ billing
def next_invoice_no():
    n = db.query("SELECT COUNT(*) AS n FROM invoices", one=True)["n"] + 1
    return f"INV-{datetime.now():%Y}-{n:06d}"


def build_line(item):
    qty = float(item.get("quantity", 1))
    price = float(item["unit_price"])
    if qty <= 0 or price < 0:
        raise ApiError("quantity must be > 0 and unit_price >= 0", 422)
    rate = float(item.get("vat_rate", 0))
    line = money(qty * price)
    return {
        "item_type": item.get("item_type", "service"), "code": item.get("code"),
        "description": item["description"], "quantity": qty, "unit_price": price,
        "vat_rate": rate, "line_total": line,
    }


def resolve_item(raw):
    """Turn {service_code} / {medicine_id} / free lines into priced invoice lines."""
    if raw.get("service_code"):
        s = db.query("SELECT * FROM services WHERE code = ?", (raw["service_code"],), one=True)
        if not s:
            raise ApiError(f"Unknown service code {raw['service_code']}", 422)
        return build_line({"item_type": "service", "code": s["code"], "description": s["description"],
                           "quantity": raw.get("quantity", 1), "unit_price": s["price"],
                           "vat_rate": vat_rate_for(s["vat_category"])})
    if raw.get("medicine_id"):
        m = db.query("SELECT * FROM medicines WHERE id = ?", (raw["medicine_id"],), one=True)
        if not m:
            raise ApiError(f"Unknown medicine {raw['medicine_id']}", 422)
        return build_line({"item_type": "medicine", "code": m["code"], "description": f"{m['name']} {m['strength'] or ''}".strip(),
                           "quantity": raw.get("quantity", 1), "unit_price": m["unit_price"],
                           "vat_rate": 0.0 if m["mohap_registered"] else vat_rate_for("standard")})
    if "description" not in raw or "unit_price" not in raw:
        raise ApiError("Each item needs service_code, medicine_id, or description + unit_price", 422)
    return build_line(raw)


def recalc_invoice(invoice_id):
    inv = db.query("SELECT * FROM invoices WHERE id = ?", (invoice_id,), one=True)
    items = db.query("SELECT * FROM invoice_items WHERE invoice_id = ?", (invoice_id,))
    subtotal = money(sum(i["line_total"] for i in items))
    vat = money(sum(i["line_total"] * i["vat_rate"] for i in items))
    total = money(subtotal + vat)
    insurer_share = 0.0
    if inv["insurer_id"]:
        ins = db.query("SELECT * FROM insurers WHERE id = ?", (inv["insurer_id"],), one=True)
        copay = (ins["default_copay_pct"] or 0) / 100.0
        insurer_share = money(total * (1 - copay))
    patient_share = money(total - insurer_share)
    db.update("invoices", invoice_id, {"subtotal": subtotal, "vat_amount": vat, "total": total,
                                       "insurer_share": insurer_share, "patient_share": patient_share})


def create_invoice(patient_id, items, insurer_id=None, encounter_id=None, admission_id=None, icd10_codes=None,
                   use_patient_insurance=True):
    patient = db.query("SELECT * FROM patients WHERE id = ?", (patient_id,), one=True)
    if not patient:
        raise ApiError("Patient not found", 404)
    if insurer_id is None and use_patient_insurance:
        exp = patient.get("insurance_expiry")
        if patient.get("insurer_id") and (not exp or exp >= date.today().isoformat()):
            insurer_id = patient["insurer_id"]
    lines = [resolve_item(i) for i in items]
    if not lines:
        raise ApiError("Invoice needs at least one item", 422)
    inv_id = db.insert("invoices", {
        "invoice_no": next_invoice_no(), "patient_id": patient_id, "encounter_id": encounter_id,
        "admission_id": admission_id, "insurer_id": insurer_id,
        "icd10_codes": ",".join(icd10_codes) if isinstance(icd10_codes, list) else icd10_codes,
        "status": "issued",
    }, commit=False)
    for line in lines:
        db.insert("invoice_items", {**line, "invoice_id": inv_id}, commit=False)
    db.get_db().commit()
    recalc_invoice(inv_id)
    return get_invoice(inv_id)


def get_invoice(inv_id):
    inv = db.query("SELECT * FROM invoices WHERE id = ?", (inv_id,), one=True)
    if not inv:
        raise ApiError("Invoice not found", 404)
    inv["items"] = db.query("SELECT * FROM invoice_items WHERE invoice_id = ?", (inv_id,))
    inv["payments"] = db.query("SELECT * FROM payments WHERE invoice_id = ?", (inv_id,))
    inv["currency"] = "AED"
    patient_paid = sum(p["amount"] for p in inv["payments"] if p["method"] != "insurance")
    insurer_paid = sum(p["amount"] for p in inv["payments"] if p["method"] == "insurance")
    # If the claim is rejected the patient becomes liable for the insurer's share too.
    patient_liability = inv["total"] if inv["claim_status"] == "rejected" else inv["patient_share"]
    inv["patient_due"] = money(max(0.0, patient_liability - patient_paid))
    inv["insurer_due"] = 0.0 if inv["claim_status"] == "rejected" else money(max(0.0, inv["insurer_share"] - insurer_paid))
    inv["balance_due"] = money(max(0.0, inv["total"] - inv["paid_amount"]))
    return inv


def record_payment(inv_id, amount, method, reference=None):
    inv = get_invoice(inv_id)
    if inv["status"] in ("void", "paid"):
        raise ApiError(f"Invoice is {inv['status']}", 409)
    amount = money(float(amount))
    if amount <= 0:
        raise ApiError("Amount must be positive", 422)
    due = inv["insurer_due"] if method == "insurance" else inv["patient_due"]
    if amount > due + 0.001:
        who = "insurer" if method == "insurance" else "patient"
        raise ApiError(f"Amount exceeds {who} balance due (AED {due:.2f})", 422)
    db.insert("payments", {"invoice_id": inv_id, "amount": amount, "method": method, "reference": reference}, commit=False)
    paid = money(inv["paid_amount"] + amount)
    status = "paid" if paid + 0.001 >= inv["total"] else "partially_paid"
    db.update("invoices", inv_id, {"paid_amount": paid, "status": status})
    return get_invoice(inv_id)

from flask import Blueprint, g, jsonify, request

from .. import db, ipd, market, services
from ..ai.clinical import suggest_icd10
from ..ai.triage import triage
from ..india import mask_aadhaar
from ..auth import CLINICAL, FRONT_DESK, ApiError, audit, roles_required
from ..utils import body, get_or_404, paginate

bp = Blueprint("patients", __name__, url_prefix="/api/patients")


@bp.get("")
@roles_required(*FRONT_DESK, "billing", "pharmacist")
def list_patients():
    limit, offset = paginate()
    q = request.args.get("q", "").strip()
    sql, args = "SELECT * FROM patients", []
    if q:
        like = f"%{q}%"
        digits = "".join(ch for ch in q if ch.isdigit())
        sql += (" WHERE first_name LIKE ? OR last_name LIKE ? OR (first_name || ' ' || last_name) LIKE ? "
                "OR full_name_ar LIKE ? OR mrn LIKE ? OR emirates_id LIKE ? OR abha_number LIKE ? OR phone LIKE ?")
        args = [like] * 8
        if len(digits) >= 4:  # phone typed with spaces or without the country code; ID typed without dashes
            sql += (" OR REPLACE(phone, '+', '') LIKE ? OR REPLACE(emirates_id, '-', '') LIKE ? "
                    "OR REPLACE(abha_number, '-', '') LIKE ?")
            args += [f"%{digits}%"] * 3
    rows = db.query(sql + " ORDER BY id DESC LIMIT ? OFFSET ?", (*args, limit, offset))
    audit("search", "patient", detail=f"q={q} n={len(rows)}")
    return jsonify(rows)


@bp.post("")
@roles_required(*FRONT_DESK)
def create_patient():
    p = services.register_patient(body())
    audit("create", "patient", p["id"])
    return jsonify(p), 201


@bp.get("/lookup")
@roles_required(*FRONT_DESK, "billing", "pharmacist")
def lookup():
    p = services.find_patient(emirates_id=request.args.get("emirates_id"), abha_number=request.args.get("abha_number"),
                              phone=request.args.get("phone"),
                              mrn=request.args.get("mrn"))
    if not p:
        raise ApiError("Patient not found", 404)
    audit("lookup", "patient", p["id"])
    return jsonify(p)


@bp.get("/<int:pid>")
@roles_required(*FRONT_DESK, "billing", "pharmacist")
def get_patient(pid):
    p = get_or_404("patients", pid, "Patient")
    p["age"] = services.age_of(p.get("dob"))
    p["aadhaar_masked"] = mask_aadhaar(p.get("aadhaar_last4"))
    p["appointments"] = db.query(
        "SELECT a.*, s.full_name AS doctor_name FROM appointments a JOIN staff s ON s.id = a.doctor_id "
        "WHERE a.patient_id = ? ORDER BY a.start_time DESC LIMIT 20", (pid,))
    if g.user["role"] in CLINICAL:
        p["encounters"] = db.query("SELECT * FROM encounters WHERE patient_id = ? ORDER BY id DESC LIMIT 20", (pid,))
        p["admissions"] = db.query("SELECT * FROM admissions WHERE patient_id = ? ORDER BY id DESC", (pid,))
    ins = db.query("SELECT name FROM insurers WHERE id = ?", (p["insurer_id"],), one=True) if p.get("insurer_id") else None
    p["insurer_name"] = ins["name"] if ins else None
    act = db.query("SELECT id FROM admissions WHERE patient_id = ? AND status = 'admitted'", (pid,), one=True)
    p["active_admission_id"] = act["id"] if act else None
    p["invoices"] = db.query("SELECT id, invoice_no, total, status, created_at FROM invoices WHERE patient_id = ? "
                             "ORDER BY id DESC LIMIT 20", (pid,))
    audit("read", "patient", pid)
    return jsonify(p)


@bp.patch("/<int:pid>")
@roles_required(*FRONT_DESK)
def update_patient(pid):
    get_or_404("patients", pid, "Patient")
    data = services.clean_patient(body(), partial=True)
    for col, label in (("emirates_id", "Emirates ID"), ("abha_number", "ABHA number")):
        if data.get(col) and db.query(f"SELECT id FROM patients WHERE {col} = ? AND id != ?", (data[col], pid), one=True):
            raise ApiError(f"Another patient already has this {label}", 409)
    db.update("patients", pid, data)
    audit("update", "patient", pid, detail=",".join(data.keys()))
    return jsonify(db.query("SELECT * FROM patients WHERE id = ?", (pid,), one=True))


@bp.post("/<int:pid>/encounters")
@roles_required("doctor", "nurse")
def add_encounter(pid):
    get_or_404("patients", pid, "Patient")
    d = body()
    codes = d.get("icd10_codes")
    suggestions = suggest_icd10(" ".join(filter(None, [d.get("diagnosis_text"), d.get("chief_complaint")])))
    if not codes and suggestions:
        codes = [suggestions[0]["code"]]
    eid = db.insert("encounters", {
        "patient_id": pid,
        "doctor_id": d.get("doctor_id") or g.user.get("staff_id"),
        "appointment_id": d.get("appointment_id"),
        "encounter_type": d.get("encounter_type", "outpatient"),
        "chief_complaint": d.get("chief_complaint"),
        "notes": d.get("notes"),
        "diagnosis_text": d.get("diagnosis_text"),
        "icd10_codes": ",".join(codes) if isinstance(codes, list) else codes,
        "vitals": d.get("vitals") if isinstance(d.get("vitals"), str) else (None if d.get("vitals") is None else str(d["vitals"])),
        "is_mlc": 1 if d.get("is_mlc") else 0,
        "mlc_number": (d.get("mlc_number") or ipd.next_mlc_number()) if d.get("is_mlc") else None,
    })
    if d.get("appointment_id"):
        appt = db.query("SELECT status FROM appointments WHERE id = ?", (d["appointment_id"],), one=True)
        if appt and appt["status"] in ("booked", "checked_in"):
            db.update("appointments", d["appointment_id"], {"status": "completed"})
    audit("create", "encounter", eid, detail=f"patient={pid}")
    enc = db.query("SELECT * FROM encounters WHERE id = ?", (eid,), one=True)
    enc["icd10_suggestions"] = suggestions
    if market.current().code == "IN" and not enc["is_mlc"]:
        tri = triage(" ".join(filter(None, [d.get("chief_complaint"), d.get("diagnosis_text"), d.get("notes")])))
        if tri["mlc_suggested"]:
            enc["mlc_suggestion"] = {"reasons": tri["mlc_reasons"], "message": "This looks like a medico-legal case "
                                     "(accident / assault / burns / poisoning / self-harm). Mark it as MLC and inform the police."}
    return jsonify(enc), 201


@bp.get("/<int:pid>/encounters")
@roles_required(*CLINICAL)
def list_encounters(pid):
    get_or_404("patients", pid, "Patient")
    audit("read", "encounter", detail=f"patient={pid}")
    return jsonify(db.query("SELECT * FROM encounters WHERE patient_id = ? ORDER BY id DESC", (pid,)))

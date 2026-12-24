from datetime import datetime, timedelta

from flask import Blueprint, jsonify, request

from .. import db, ipd, market, services
from ..ai.clinical import suggest_ward_type
from ..auth import CLINICAL, ApiError, audit, roles_required
from ..utils import body, get_or_404, pick, require

bp = Blueprint("beds", __name__, url_prefix="/api")


@bp.get("/wards")
@roles_required()
def wards():
    return jsonify(db.query(
        "SELECT w.*, COUNT(b.id) AS beds, SUM(CASE WHEN b.status='available' THEN 1 ELSE 0 END) AS available, "
        "SUM(CASE WHEN b.status='occupied' THEN 1 ELSE 0 END) AS occupied FROM wards w "
        "LEFT JOIN beds b ON b.ward_id = w.id GROUP BY w.id ORDER BY w.name"))


@bp.post("/wards")
@roles_required("admin")
def add_ward():
    d = body()
    require(d, "name", "ward_type")
    wid = db.insert("wards", pick(d, ("name", "ward_type", "gender_policy", "daily_rate")))
    for i in range(int(d.get("bed_count", 0))):
        db.insert("beds", {"ward_id": wid, "bed_no": f"{d['name'][:3].upper()}-{i + 1:02d}"})
    return jsonify({"id": wid}), 201


@bp.get("/beds")
@roles_required()
def beds():
    sql = ("SELECT b.*, w.name AS ward_name, w.ward_type, w.gender_policy, a.id AS admission_id, "
           "p.first_name || ' ' || p.last_name AS patient_name FROM beds b JOIN wards w ON w.id = b.ward_id "
           "LEFT JOIN admissions a ON a.bed_id = b.id AND a.status = 'admitted' "
           "LEFT JOIN patients p ON p.id = a.patient_id WHERE 1=1")
    args = []
    if request.args.get("status"):
        sql += " AND b.status = ?"
        args.append(request.args["status"])
    if request.args.get("ward_type"):
        sql += " AND w.ward_type = ?"
        args.append(request.args["ward_type"])
    return jsonify(db.query(sql + " ORDER BY w.name, b.bed_no", args))


@bp.post("/beds/<int:bid>/status")
@roles_required("nurse")
def bed_status(bid):
    bed = get_or_404("beds", bid, "Bed")
    status = body().get("status")
    if status not in ("available", "cleaning", "maintenance"):
        raise ApiError("status must be available, cleaning or maintenance", 422)
    if bed["status"] == "occupied":
        raise ApiError("Bed is occupied; discharge or transfer the patient first", 409)
    db.update("beds", bid, {"status": status})
    return jsonify(get_or_404("beds", bid))


def suggest_bed(patient, ward_type):
    gender_ok = {"M": ("male", "mixed"), "F": ("female", "mixed")}.get(patient.get("gender"), ("male", "female", "mixed"))
    marks = ",".join("?" for _ in gender_ok)
    for wt in (ward_type, "general"):
        bed = db.query(
            f"SELECT b.*, w.name AS ward_name, w.ward_type FROM beds b JOIN wards w ON w.id = b.ward_id "
            f"WHERE b.status = 'available' AND w.ward_type = ? AND w.gender_policy IN ({marks}) "
            f"ORDER BY (SELECT COUNT(*) FROM beds b2 WHERE b2.ward_id = w.id AND b2.status='available') DESC, b.bed_no LIMIT 1",
            (wt, *gender_ok), one=True)
        if bed or wt == "general" or ward_type in ("icu", "isolation"):
            return bed
    return None


@bp.get("/beds/suggest")
@roles_required(*CLINICAL, "receptionist")
def bed_suggest():
    patient = get_or_404("patients", request.args.get("patient_id", type=int), "Patient")
    wt = request.args.get("ward_type") or suggest_ward_type(
        age=services.age_of(patient.get("dob")), triage_level=request.args.get("triage_level", type=int),
        reason=request.args.get("reason", ""), pregnant=request.args.get("pregnant") == "1")
    return jsonify({"ward_type": wt, "bed": suggest_bed(patient, wt)})


@bp.get("/admissions")
@roles_required(*CLINICAL, "receptionist", "billing")
def admissions():
    status = request.args.get("status", "admitted")
    return jsonify(db.query(
        "SELECT a.*, p.first_name || ' ' || p.last_name AS patient_name, p.mrn, b.bed_no, w.name AS ward_name "
        "FROM admissions a JOIN patients p ON p.id = a.patient_id JOIN beds b ON b.id = a.bed_id "
        "JOIN wards w ON w.id = b.ward_id WHERE a.status = ? ORDER BY a.admitted_at DESC", (status,)))


@bp.post("/admissions")
@roles_required("doctor", "nurse")
def admit():
    d = body()
    require(d, "patient_id")
    patient = get_or_404("patients", d["patient_id"], "Patient")
    if db.query("SELECT id FROM admissions WHERE patient_id = ? AND status = 'admitted'", (patient["id"],), one=True):
        raise ApiError("Patient is already admitted", 409)
    ward_type = d.get("ward_type") or suggest_ward_type(
        age=services.age_of(patient.get("dob")), triage_level=d.get("triage_level"), reason=d.get("reason", ""),
        pregnant=bool(d.get("pregnant")), infectious=bool(d.get("infectious")))
    if d.get("bed_id"):
        bed = get_or_404("beds", d["bed_id"], "Bed")
        if bed["status"] != "available":
            raise ApiError(f"Bed is {bed['status']}", 409)
    else:
        bed = suggest_bed(patient, ward_type)
        if not bed:
            raise ApiError(f"No available bed for ward type '{ward_type}'", 409)
    # Payer: explicit, or the patient's valid insurance (cashless), else self-pay
    insurer_id, payer = d.get("insurer_id"), d.get("payer")
    if not payer:
        exp = patient.get("insurance_expiry")
        valid = patient.get("insurer_id") and (not exp or exp >= datetime.now().date().isoformat())
        payer, insurer_id = ("insurance", patient["insurer_id"]) if valid else ("self", None)
    elif payer != "self" and not insurer_id:
        insurer_id = patient.get("insurer_id")
    if d.get("package_id"):
        get_or_404("packages", d["package_id"], "Package")
    mlc = bool(d.get("is_mlc"))
    aid = db.insert("admissions", {
        "patient_id": patient["id"], "bed_id": bed["id"], "attending_doctor_id": d.get("attending_doctor_id"),
        "reason": d.get("reason"), "expected_discharge": d.get("expected_discharge"),
        "payer": payer, "insurer_id": insurer_id if payer != "self" else None, "package_id": d.get("package_id"),
        "is_mlc": 1 if mlc else 0, "mlc_number": (d.get("mlc_number") or ipd.next_mlc_number()) if mlc else None,
        "police_station": d.get("police_station"), "admitted_at": ipd.now_iso(),
    }, commit=False)
    db.update("beds", bed["id"], {"status": "occupied"})
    audit("admit", "admission", aid, detail=f"patient={patient['id']} bed={bed['id']}")
    adm = db.query("SELECT * FROM admissions WHERE id = ?", (aid,), one=True)
    adm["ward_type"] = ward_type
    return jsonify(adm), 201


@bp.post("/admissions/<int:aid>/transfer")
@roles_required("doctor", "nurse")
def transfer(aid):
    adm = get_or_404("admissions", aid, "Admission")
    if adm["status"] != "admitted":
        raise ApiError("Admission is closed", 409)
    new_bed = get_or_404("beds", body().get("bed_id"), "Bed")
    if new_bed["status"] != "available":
        raise ApiError(f"Bed is {new_bed['status']}", 409)
    db.update("beds", adm["bed_id"], {"status": "cleaning"}, commit=False)
    db.update("beds", new_bed["id"], {"status": "occupied"}, commit=False)
    db.update("admissions", aid, {"bed_id": new_bed["id"]})
    audit("transfer", "admission", aid, detail=f"{adm['bed_id']}->{new_bed['id']}")
    return jsonify(get_or_404("admissions", aid))


@bp.post("/admissions/<int:aid>/discharge")
@roles_required("doctor", "nurse")
def discharge(aid):
    adm = get_or_404("admissions", aid, "Admission")
    if adm["status"] != "admitted":
        raise ApiError("Already discharged", 409)
    d = body()
    now = datetime.now()
    db.update("admissions", aid, {"status": "discharged", "discharged_at": now.isoformat(timespec="minutes"),
                                  "discharge_summary": d.get("discharge_summary")}, commit=False)
    db.update("beds", adm["bed_id"], {"status": "cleaning"})
    invoice = None
    if d.get("create_invoice", True):
        invoice = ipd.final_invoice(aid, icd10_codes=d.get("icd10_codes"), extra_items=d.get("extra_items"))
    audit("discharge", "admission", aid)
    return jsonify({"admission": get_or_404("admissions", aid), "invoice": invoice})


@bp.get("/beds/occupancy")
@roles_required()
def occupancy():
    rows = db.query("SELECT w.ward_type, b.status, COUNT(*) AS n FROM beds b JOIN wards w ON w.id = b.ward_id "
                    "GROUP BY w.ward_type, b.status")
    by_type = {}
    for r in rows:
        t = by_type.setdefault(r["ward_type"], {"total": 0, "available": 0, "occupied": 0, "cleaning": 0, "maintenance": 0})
        t[r["status"]] += r["n"]
        t["total"] += r["n"]
    total = sum(t["total"] for t in by_type.values()) or 1
    occupied = sum(t["occupied"] for t in by_type.values())
    tomorrow = (datetime.now() + timedelta(days=1)).isoformat()
    due_out = db.query("SELECT COUNT(*) AS n FROM admissions WHERE status='admitted' AND expected_discharge IS NOT NULL "
                       "AND expected_discharge <= ?", (tomorrow,), one=True)["n"]
    # Simple forecast: average admissions per day over the last 14 days
    recent = db.query("SELECT COUNT(*) AS n FROM admissions WHERE admitted_at >= datetime('now','-14 days')", one=True)["n"]
    expected_in = round(recent / 14, 1)
    forecast = max(0, occupied - due_out + expected_in)
    return jsonify({
        "by_ward_type": by_type, "total_beds": total, "occupied": occupied,
        "occupancy_rate": round(occupied / total, 3),
        "forecast_24h": {"expected_discharges": due_out, "expected_admissions": expected_in,
                         "projected_occupied": round(forecast, 1), "projected_rate": round(forecast / total, 3),
                         "alert": forecast / total >= 0.9},
    })

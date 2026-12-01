from datetime import date, datetime, timedelta

from flask import Blueprint, jsonify, request

from .. import db
from ..auth import ApiError, audit, roles_required
from ..uae import normalize_uae_phone
from ..utils import body, filter_value, get_or_404, pick, require

bp = Blueprint("staff", __name__, url_prefix="/api")

STAFF_FIELDS = ("full_name", "full_name_ar", "role", "department_id", "specialty", "license_no", "license_expiry",
                "languages", "phone", "email", "consultation_fee", "shift_start", "shift_end", "working_days", "active")


@bp.get("/departments")
@roles_required()
def departments():
    return jsonify(db.query(
        "SELECT d.*, (SELECT COUNT(*) FROM staff s WHERE s.department_id = d.id AND s.role='doctor' AND s.active=1) "
        "AS doctors FROM departments d ORDER BY name_en"))


@bp.post("/departments")
@roles_required("admin")
def add_department():
    d = body()
    require(d, "code", "name_en", "name_ar")
    if db.query("SELECT id FROM departments WHERE code = ?", (d["code"],), one=True):
        raise ApiError("Department code exists", 409)
    did = db.insert("departments", pick(d, ("code", "name_en", "name_ar")))
    audit("create", "department", did)
    return jsonify({"id": did}), 201


def _validate_staff(d, partial=False):
    data = pick(d, STAFF_FIELDS)
    if not partial:
        require(data, "full_name", "role")
    if "role" in data and data["role"] not in ("doctor", "nurse", "receptionist", "pharmacist", "billing", "admin", "technician"):
        raise ApiError("Invalid role", 422)
    if data.get("phone"):
        data["phone"] = normalize_uae_phone(data["phone"]) or data["phone"]
    for h in ("shift_start", "shift_end"):
        if h in data and not (0 <= int(data[h]) <= 24):
            raise ApiError(f"{h} must be 0-24", 422)
    if data.get("role") == "doctor" and not partial and not data.get("license_no"):
        raise ApiError("Doctors require a professional licence number (DHA/DOH/MOHAP)", 422)
    return data


@bp.get("/staff")
@roles_required()
def list_staff():
    sql = ("SELECT s.*, d.code AS department_code, d.name_en AS department_name FROM staff s "
           "LEFT JOIN departments d ON d.id = s.department_id WHERE 1=1")
    args = []
    for f, col in (("role", "s.role"), ("department", "d.code"), ("department_id", "s.department_id")):
        if request.args.get(f):
            sql += f" AND {col} = ?"
            args.append(filter_value(f) if f == "department_id" else request.args[f])
    if request.args.get("language"):
        sql += " AND (',' || s.languages || ',') LIKE ?"
        args.append(f"%,{request.args['language']},%")
    if request.args.get("active", "1") == "1":
        sql += " AND s.active = 1"
    return jsonify(db.query(sql + " ORDER BY s.full_name", args))


@bp.post("/staff")
@roles_required("admin")
def add_staff():
    sid = db.insert("staff", _validate_staff(body()))
    audit("create", "staff", sid)
    return jsonify(db.query("SELECT * FROM staff WHERE id = ?", (sid,), one=True)), 201


@bp.get("/staff/<int:sid>")
@roles_required()
def get_staff(sid):
    return jsonify(get_or_404("staff", sid, "Staff member"))


@bp.patch("/staff/<int:sid>")
@roles_required("admin")
def update_staff(sid):
    get_or_404("staff", sid, "Staff member")
    db.update("staff", sid, _validate_staff(body(), partial=True))
    audit("update", "staff", sid)
    return jsonify(db.query("SELECT * FROM staff WHERE id = ?", (sid,), one=True))


@bp.get("/staff/<int:sid>/schedule")
@roles_required()
def schedule(sid):
    get_or_404("staff", sid, "Staff member")
    day = request.args.get("date") or date.today().isoformat()
    try:
        start = datetime.fromisoformat(day)
    except ValueError:
        raise ApiError("date must be YYYY-MM-DD", 422)
    end = start + timedelta(days=int(request.args.get("days", 1)))
    rows = db.query(
        "SELECT a.*, p.first_name || ' ' || p.last_name AS patient_name, p.mrn FROM appointments a "
        "JOIN patients p ON p.id = a.patient_id WHERE a.doctor_id = ? AND a.start_time >= ? AND a.start_time < ? "
        "ORDER BY a.start_time", (sid, start.isoformat(), end.isoformat()))
    return jsonify(rows)


@bp.get("/staff/license-alerts")
@roles_required("admin")
def license_alerts():
    days = int(request.args.get("days", 60))
    cutoff = (date.today() + timedelta(days=days)).isoformat()
    return jsonify(db.query(
        "SELECT id, full_name, role, license_no, license_expiry FROM staff WHERE active = 1 AND license_no IS NOT NULL "
        "AND license_expiry IS NOT NULL AND license_expiry <= ? ORDER BY license_expiry", (cutoff,)))

"""OPD token queue: tokens per department per day, priority order, call-next, public 'now serving' board.

Indian OPDs run on tokens rather than exact times: the patient registers at the counter, gets a
token (e.g. GM-012), and waits until the number is shown and called out. Seniors (60+), pregnant
women, people with disabilities and emergencies are called ahead of the normal queue.
"""
from datetime import date, datetime

from flask import Blueprint, current_app, jsonify, render_template, request

from .. import db, services
from ..auth import CLINICAL, ApiError, audit, rate_limit, roles_required
from ..integrations import sms
from ..utils import body, get_or_404, require

bp = Blueprint("queue", __name__)

PRIORITY_ORDER = ("CASE t.priority WHEN 'emergency' THEN 0 WHEN 'pregnant' THEN 1 WHEN 'disabled' THEN 1 "
                  "WHEN 'senior' THEN 1 ELSE 2 END")
TRANSITIONS = {
    "waiting": {"called", "skipped", "cancelled"},
    "called": {"in_consult", "skipped", "waiting", "done"},
    "in_consult": {"done"},
    "skipped": {"waiting", "cancelled"},
    "done": set(), "cancelled": set(),
}


def _today():
    return date.today().isoformat()


def _now():
    return datetime.now().isoformat(sep=" ", timespec="seconds")


def _room(dept, doctor):
    return (doctor or {}).get("room") or (dept["name_en"] if dept else None)


def _waiting_ahead(tok):
    return db.query(
        f"SELECT COUNT(*) AS n FROM opd_tokens t WHERE t.token_date = ? AND t.department_id = ? AND t.status = 'waiting' "
        f"AND t.id != ? AND ({PRIORITY_ORDER} < ? OR ({PRIORITY_ORDER} = ? AND t.token_no < ?))",
        (tok["token_date"], tok["department_id"], tok["id"], _rank(tok["priority"]), _rank(tok["priority"]),
         tok["token_no"]), one=True)["n"]


def _rank(priority):
    return {"emergency": 0, "pregnant": 1, "disabled": 1, "senior": 1}.get(priority, 2)


def _doctors_on_duty(dept_id):
    wd = str(datetime.now().weekday())
    rows = db.query("SELECT working_days FROM staff WHERE role = 'doctor' AND active = 1 AND department_id = ?", (dept_id,))
    return max(1, sum(1 for r in rows if wd in (r["working_days"] or "").split(",")))


def wait_minutes(tok):
    if tok["status"] != "waiting":
        return 0
    per = current_app.config.get("AVG_CONSULT_MINUTES", 10)
    return round(_waiting_ahead(tok) * per / _doctors_on_duty(tok["department_id"]))


def get_token(tid):
    tok = db.query("SELECT t.*, d.code AS department_code, d.name_en AS department_name, d.name_hi AS department_name_hi, "
                   "p.first_name || ' ' || p.last_name AS patient_name, p.mrn, s.full_name AS doctor_name "
                   "FROM opd_tokens t JOIN departments d ON d.id = t.department_id "
                   "LEFT JOIN patients p ON p.id = t.patient_id LEFT JOIN staff s ON s.id = t.doctor_id "
                   "WHERE t.id = ?", (tid,), one=True)
    if not tok:
        raise ApiError("Token not found", 404)
    tok["wait_minutes"] = wait_minutes(tok)
    tok["ahead"] = _waiting_ahead(tok) if tok["status"] == "waiting" else 0
    return tok


def issue_token(department_id, patient_id=None, doctor_id=None, appointment_id=None, priority=None, send_sms=True):
    dept = get_or_404("departments", department_id, "Department")
    doctor = get_or_404("staff", doctor_id, "Doctor") if doctor_id else None
    patient = get_or_404("patients", patient_id, "Patient") if patient_id else None
    if patient and not priority:
        age = services.age_of(patient.get("dob"))
        priority = "senior" if age is not None and age >= 60 else "normal"
    priority = priority or "normal"
    if priority not in ("normal", "senior", "disabled", "pregnant", "emergency"):
        raise ApiError("Invalid priority", 422)
    if patient:
        dup = db.query("SELECT id, label FROM opd_tokens WHERE token_date = ? AND department_id = ? AND patient_id = ? "
                       "AND status IN ('waiting','called','in_consult')", (_today(), dept["id"], patient["id"]), one=True)
        if dup:
            raise ApiError(f"{patient['first_name']} {patient['last_name']} already has token {dup['label']} "
                           f"in {dept['name_en']} today", 409, {"token_id": dup["id"], "label": dup["label"]})
    for _ in range(3):  # two counters issuing at the same moment: retry on the unique index
        n = db.query("SELECT COALESCE(MAX(token_no), 0) AS n FROM opd_tokens WHERE token_date = ? AND department_id = ?",
                     (_today(), dept["id"]), one=True)["n"] + 1
        try:
            tid = db.insert("opd_tokens", {
                "token_date": _today(), "department_id": dept["id"], "doctor_id": doctor_id, "token_no": n,
                "label": f"{dept['code']}-{n:03d}", "patient_id": patient_id, "appointment_id": appointment_id,
                "priority": priority, "room": _room(dept, doctor), "created_at": _now()})
            break
        except Exception as e:  # unique violation
            db.get_db().rollback()
            if "unique" not in str(e).lower():
                raise
    else:
        raise ApiError("Could not issue a token; try again", 503)
    tok = get_token(tid)
    if send_sms and patient and patient.get("phone"):
        sms.send(patient["phone"], "token", sms.lang_for(patient), token=tok["label"],
                 department=dept["name_en"], room=tok["room"] or "", wait=tok["wait_minutes"])
    return tok


@bp.post("/api/opd/tokens")
@roles_required("receptionist", "nurse")
def create_token():
    d = body()
    require(d, "department_id")
    tok = issue_token(d["department_id"], d.get("patient_id"), d.get("doctor_id"), d.get("appointment_id"),
                      d.get("priority"), d.get("sms", True))
    audit("issue_token", "opd_token", tok["id"], detail=tok["label"])
    return jsonify(tok), 201


@bp.post("/api/appointments/<int:aid>/check-in")
@roles_required("receptionist", "nurse")
def check_in(aid):
    """Patient arrives for a booked appointment: mark checked-in and issue an OPD token."""
    appt = get_or_404("appointments", aid, "Appointment")
    existing = db.query("SELECT id FROM opd_tokens WHERE appointment_id = ?", (aid,), one=True)
    if existing:
        return jsonify(get_token(existing["id"]))
    services.set_appointment_status(aid, "checked_in")
    doctor = get_or_404("staff", appt["doctor_id"], "Doctor")
    tok = issue_token(appt["department_id"] or doctor["department_id"], appt["patient_id"], appt["doctor_id"], aid,
                      body().get("priority"))
    audit("check_in", "appointment", aid, detail=tok["label"])
    return jsonify(tok), 201


@bp.get("/api/opd/queue")
@roles_required(*CLINICAL, "receptionist")
def staff_queue():
    sql = ("SELECT t.id FROM opd_tokens t WHERE t.token_date = ?")
    args = [request.args.get("date") or _today()]
    for f in ("department_id", "doctor_id"):
        if request.args.get(f):
            sql += f" AND t.{f} = ?"
            args.append(int(request.args[f]))
    if request.args.get("status"):
        sql += " AND t.status = ?"
        args.append(request.args["status"])
    rows = db.query(sql + f" ORDER BY CASE WHEN t.status IN ('called','in_consult') THEN 0 WHEN t.status = 'waiting' "
                          f"THEN 1 ELSE 2 END, {PRIORITY_ORDER}, t.token_no", args)
    return jsonify([get_token(r["id"]) for r in rows])


@bp.post("/api/opd/call-next")
@roles_required("doctor", "nurse", "receptionist")
def call_next():
    d = body()
    require(d, "department_id")
    args = [_today(), int(d["department_id"])]
    sql = "SELECT t.* FROM opd_tokens t WHERE t.token_date = ? AND t.department_id = ? AND t.status = 'waiting'"
    if d.get("doctor_id"):  # this doctor's own tokens, or unassigned ones
        sql += " AND (t.doctor_id = ? OR t.doctor_id IS NULL)"
        args.append(int(d["doctor_id"]))
    nxt = db.query(sql + f" ORDER BY {PRIORITY_ORDER}, t.token_no LIMIT 1", args, one=True)
    if not nxt:
        return jsonify({"token": None, "message": "No one waiting"})
    doctor = db.query("SELECT * FROM staff WHERE id = ?", (d["doctor_id"],), one=True) if d.get("doctor_id") else None
    room = d.get("room") or (doctor or {}).get("room") or nxt["room"]
    db.update("opd_tokens", nxt["id"], {"status": "called", "called_at": _now(), "room": room,
                                        "doctor_id": nxt["doctor_id"] or d.get("doctor_id")})
    audit("call_token", "opd_token", nxt["id"], detail=nxt["label"])
    return jsonify({"token": get_token(nxt["id"])})


@bp.post("/api/opd/tokens/<int:tid>/status")
@roles_required("doctor", "nurse", "receptionist")
def token_status(tid):
    d = body()
    require(d, "status")
    tok = get_or_404("opd_tokens", tid, "Token")
    if d["status"] not in TRANSITIONS.get(tok["status"], set()):
        raise ApiError(f"Cannot change token from {tok['status']} to {d['status']}", 409)
    upd = {"status": d["status"]}
    if d["status"] == "called":
        upd["called_at"] = _now()
    if d["status"] == "done":
        upd["done_at"] = _now()
        if tok["appointment_id"]:
            appt = get_or_404("appointments", tok["appointment_id"])
            if appt["status"] == "checked_in":
                services.set_appointment_status(appt["id"], "completed")
    db.update("opd_tokens", tid, upd)
    audit("token_status", "opd_token", tid, detail=d["status"])
    return jsonify(get_token(tid))


# ------------------------------------------------------------------ public display (no names, no login)
def board(dept_code=None):
    args = [_today()]
    where = "t.token_date = ?"
    if dept_code:
        where += " AND d.code = ?"
        args.append(dept_code.upper())
    serving = db.query(f"SELECT t.label, t.room, t.status, t.called_at, d.code AS department, d.name_en, d.name_hi "
                       f"FROM opd_tokens t JOIN departments d ON d.id = t.department_id WHERE {where} "
                       f"AND t.status IN ('called','in_consult') ORDER BY t.called_at DESC LIMIT 12", args)
    waiting = db.query(f"SELECT t.label, d.code AS department FROM opd_tokens t JOIN departments d ON d.id = t.department_id "
                       f"WHERE {where} AND t.status = 'waiting' ORDER BY {PRIORITY_ORDER}, t.token_no LIMIT 12", args)
    return {"date": args[0], "now": _now(), "serving": serving, "next": waiting,
            "facility": current_app.config["FACILITY_NAME"]}


@bp.get("/api/public/queue")
def public_queue():
    rate_limit("public_queue", 120)
    return jsonify(board(request.args.get("department")))


@bp.get("/queue")
def queue_page():
    depts = db.query("SELECT code, name_en, name_hi FROM departments ORDER BY name_en")
    return render_template("queue.html", facility=current_app.config["FACILITY_NAME"], departments=depts,
                           department=(request.args.get("department") or "").upper())

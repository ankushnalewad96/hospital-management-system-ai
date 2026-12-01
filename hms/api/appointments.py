from datetime import datetime, timedelta

from flask import Blueprint, current_app, jsonify, request

from .. import db, services
from ..ai import scheduler
from ..ai.triage import triage
from ..auth import FRONT_DESK, ApiError, audit, roles_required
from ..utils import body, paginate, parse_dt, require, filter_value

bp = Blueprint("appointments", __name__, url_prefix="/api/appointments")

BASE = ("SELECT a.*, p.first_name || ' ' || p.last_name AS patient_name, p.mrn, p.phone AS patient_phone, "
        "s.full_name AS doctor_name, d.name_en AS department_name FROM appointments a "
        "JOIN patients p ON p.id = a.patient_id JOIN staff s ON s.id = a.doctor_id "
        "LEFT JOIN departments d ON d.id = a.department_id WHERE 1=1")


@bp.get("")
@roles_required(*FRONT_DESK)
def list_appointments():
    limit, offset = paginate()
    sql, args = BASE, []
    if request.args.get("date"):
        day = parse_dt(request.args["date"], "date")
        sql += " AND a.start_time >= ? AND a.start_time < ?"
        args += [day.isoformat(), (day + timedelta(days=1)).isoformat()]
    for f in ("doctor_id", "patient_id", "status", "department_id"):
        if request.args.get(f):
            sql += f" AND a.{f} = ?"
            args.append(filter_value(f))
    if request.args.get("min_no_show_risk"):
        sql += " AND a.no_show_risk >= ?"
        args.append(float(request.args["min_no_show_risk"]))
    return jsonify(db.query(sql + " ORDER BY a.start_time LIMIT ? OFFSET ?", (*args, limit, offset)))


@bp.get("/slots")
@roles_required(*FRONT_DESK)
def slots():
    tri = triage(request.args["symptoms"]) if request.args.get("symptoms") else None
    dept = request.args.get("department") or (tri["department_code"] if tri else None)
    res = scheduler.find_slots(
        department_code=dept,
        doctor_id=request.args.get("doctor_id", type=int),
        start_from=parse_dt(request.args["from"], "from") if request.args.get("from") else None,
        days=request.args.get("days", 7, type=int),
        limit=request.args.get("limit", 5, type=int),
        language=request.args.get("language"),
        urgency_level=tri["level"] if tri else None,
    )
    return jsonify({"triage": tri, "department": dept, "slots": res})


@bp.post("")
@roles_required(*FRONT_DESK)
def book():
    d = body()
    require(d, "patient_id", "start_time")
    tri = triage(d["reason"]) if d.get("reason") else None
    doctor_id = d.get("doctor_id")
    start = parse_dt(d["start_time"], "start_time")
    if not doctor_id:
        # Auto-assign: best-ranked doctor in the requested / triaged department at that exact time
        dept = d.get("department") or (tri["department_code"] if tri else "IM")
        end = start + timedelta(minutes=d.get("duration_minutes") or current_app.config["SLOT_MINUTES"])
        options = scheduler.doctors_available_at(dept, start, end, language=d.get("language"))
        if not options:
            raise ApiError("No doctor available at that time in this department", 409,
                           {"alternatives": scheduler.find_slots(department_code=dept, start_from=start, limit=3)})
        doctor_id = options[0]["id"]
    appt = services.book_appointment(d["patient_id"], doctor_id, start, reason=d.get("reason"),
                                     source=d.get("source", "front_desk"),
                                     triage_level=tri["level"] if tri else None,
                                     duration_minutes=d.get("duration_minutes"))
    audit("create", "appointment", appt["id"], detail=f"patient={d['patient_id']}")
    if tri:
        appt["triage"] = tri
    return jsonify(appt), 201


@bp.get("/<int:aid>")
@roles_required(*FRONT_DESK)
def get_one(aid):
    appt = services.get_appointment(aid)
    if not appt:
        raise ApiError("Appointment not found", 404)
    return jsonify(appt)


@bp.post("/<int:aid>/status")
@roles_required(*FRONT_DESK)
def change_status(aid):
    d = body()
    require(d, "status")
    appt = services.set_appointment_status(aid, d["status"])
    audit("status", "appointment", aid, detail=d["status"])
    return jsonify(appt)


@bp.post("/<int:aid>/reschedule")
@roles_required(*FRONT_DESK)
def reschedule(aid):
    d = body()
    require(d, "start_time")
    appt = db.query("SELECT * FROM appointments WHERE id = ?", (aid,), one=True)
    if not appt:
        raise ApiError("Appointment not found", 404)
    if appt["status"] != "booked":
        raise ApiError("Only booked appointments can be rescheduled", 409)
    doctor_id = d.get("doctor_id", appt["doctor_id"])
    start = parse_dt(d["start_time"], "start_time")
    duration = (datetime.fromisoformat(appt["end_time"]) - datetime.fromisoformat(appt["start_time"]))
    end = start + duration
    doctor = db.query("SELECT * FROM staff WHERE id = ? AND role='doctor'", (doctor_id,), one=True)
    if not doctor:
        raise ApiError("Doctor not found", 404)
    if start < datetime.now():
        raise ApiError("Cannot reschedule into the past", 422)
    if not scheduler.within_shift(doctor, start, end):
        raise ApiError("Outside the doctor's working hours", 409)
    if not scheduler.is_slot_free(doctor_id, start, end, exclude_appointment_id=aid):
        raise ApiError("Slot already booked", 409,
                       {"alternatives": scheduler.find_slots(doctor_id=doctor_id, start_from=start, limit=3)})
    db.update("appointments", aid, {"doctor_id": doctor_id, "department_id": doctor["department_id"],
                                    "start_time": start.isoformat(timespec="minutes"),
                                    "end_time": end.isoformat(timespec="minutes")})
    audit("reschedule", "appointment", aid)
    return jsonify(services.get_appointment(aid))

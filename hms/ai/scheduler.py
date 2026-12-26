"""Smart scheduling: finds and ranks free slots across doctors.

Ranking balances: earliest availability, doctor workload (spreads bookings),
language match with the patient, and triage urgency (urgent cases only see
same/next-day slots).
"""
from datetime import datetime, timedelta

from flask import current_app

from .. import db


def _doctors(department_code=None, doctor_id=None):
    sql = ("SELECT s.*, d.code AS department_code, d.name_en AS department_name "
           "FROM staff s LEFT JOIN departments d ON d.id = s.department_id "
           "WHERE s.role = 'doctor' AND s.active = 1")
    args = []
    if doctor_id:
        sql += " AND s.id = ?"
        args.append(doctor_id)
    elif department_code:
        sql += " AND d.code = ?"
        args.append(department_code)
    return db.query(sql, args)


def _booked(doctor_id, day_start, day_end):
    rows = db.query(
        "SELECT start_time, end_time FROM appointments WHERE doctor_id = ? AND status IN ('booked','checked_in') "
        "AND start_time < ? AND end_time > ?",
        (doctor_id, day_end.isoformat(timespec="minutes"), day_start.isoformat(timespec="minutes")),
    )
    return [(datetime.fromisoformat(r["start_time"]), datetime.fromisoformat(r["end_time"])) for r in rows]


def is_slot_free(doctor_id, start, end, exclude_appointment_id=None):
    sql = ("SELECT id FROM appointments WHERE doctor_id = ? AND status IN ('booked','checked_in') "
           "AND start_time < ? AND end_time > ?")
    args = [doctor_id, end.isoformat(timespec="minutes"), start.isoformat(timespec="minutes")]
    if exclude_appointment_id:
        sql += " AND id != ?"
        args.append(exclude_appointment_id)
    return db.query(sql, args, one=True) is None


def within_shift(doctor, start, end):
    """Is [start, end) inside the doctor's shift? Handles 24-hour (0-24) and overnight (20-8) shifts."""
    days = [int(x) for x in str(doctor.get("working_days") or "0,1,2,3,4").split(",") if x != ""]
    s_h = int(doctor.get("shift_start") or 0) % 24
    e_h = int(doctor["shift_end"]) if doctor.get("shift_end") is not None else 17
    if e_h <= s_h:
        e_h += 24
    for back in (0, 1):  # the shift may have started the day before (overnight)
        day = start.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=back)
        if day.weekday() not in days:
            continue
        if day + timedelta(hours=s_h) <= start and end <= day + timedelta(hours=e_h):
            return True
    return False


def doctors_available_at(department_code, start, end, language=None):
    """Doctors in a department who are on shift and free for [start, end), best first."""
    out = []
    for doc in _doctors(department_code):
        if not within_shift(doc, start, end) or not is_slot_free(doc["id"], start, end):
            continue
        load = db.query("SELECT COUNT(*) AS n FROM appointments WHERE doctor_id = ? AND status = 'booked' "
                        "AND substr(start_time, 1, 10) = ?", (doc["id"], start.date().isoformat()), one=True)["n"]
        lang_bonus = 1 if language and language in (doc.get("languages") or "").split(",") else 0
        out.append((-lang_bonus, load, doc))
    out.sort(key=lambda x: (x[0], x[1]))
    return [d for _, _, d in out]


def find_slots(department_code=None, doctor_id=None, start_from=None, days=7, limit=5,
               language=None, urgency_level=None, now=None):
    now = now or datetime.now()
    slot = timedelta(minutes=current_app.config["SLOT_MINUTES"])
    start_from = max(start_from or now, now)
    if urgency_level is not None and urgency_level <= 3:
        days = min(days, 2)

    candidates = []
    for doc in _doctors(department_code, doctor_id):
        langs = [x.strip() for x in (doc.get("languages") or "").split(",")]
        workload = db.query(
            "SELECT COUNT(*) AS n FROM appointments WHERE doctor_id = ? AND status = 'booked' AND start_time >= ?",
            (doc["id"], now.isoformat(timespec="minutes")), one=True)["n"]
        for d in range(days):
            day = (start_from + timedelta(days=d)).replace(hour=0, minute=0, second=0, microsecond=0)
            if day.weekday() not in [int(x) for x in str(doc["working_days"]).split(",") if x]:
                continue
            # shift_end may be 24 (round-the-clock ER) or earlier than shift_start (night shift)
            start_h, end_h = int(doc["shift_start"] or 0) % 24, int(doc["shift_end"] if doc["shift_end"] is not None else 17)
            if end_h <= start_h:
                end_h += 24
            t = day + timedelta(hours=start_h)
            end_of_day = day + timedelta(hours=min(end_h, start_h + 24))
            busy = _booked(doc["id"], t, end_of_day)
            per_doc_day = 0
            while t + slot <= end_of_day and per_doc_day < 4:
                s, e = t, t + slot
                t += slot
                if s < start_from + timedelta(minutes=15):
                    continue
                if any(bs < e and be > s for bs, be in busy):
                    continue
                hours_away = (s - now).total_seconds() / 3600
                score = 100 - hours_away * 0.5 - workload * 1.5
                if language and language in langs:
                    score += 15
                candidates.append({
                    "doctor_id": doc["id"],
                    "doctor_name": doc["full_name"],
                    "department_code": doc["department_code"],
                    "department_name": doc["department_name"],
                    "languages": langs,
                    "start_time": s.isoformat(timespec="minutes"),
                    "end_time": e.isoformat(timespec="minutes"),
                    "fee": doc["consultation_fee"],
                    "score": round(score, 2),
                })
                per_doc_day += 1
    candidates.sort(key=lambda c: (-c["score"], c["start_time"]))
    return candidates[:limit]

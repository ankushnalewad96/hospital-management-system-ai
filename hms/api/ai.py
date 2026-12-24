from datetime import date, datetime, timedelta

from flask import Blueprint, current_app, jsonify, request

from .. import db, market, services
from ..ai import rag
from ..ai.clinical import check_prescription, suggest_icd10
from ..ai.receptionist import Receptionist
from ..ai.triage import triage
from ..auth import ApiError, audit, block_in_demo, rate_limit, roles_required
from ..utils import body, require

bp = Blueprint("ai", __name__, url_prefix="/api")


# ------------------------------------------------------------ public (patient-facing)
@bp.post("/ai/receptionist")
def receptionist():
    """Public chat endpoint for website widget / WhatsApp / kiosk."""
    rate_limit("public_ai", current_app.config["RATE_LIMIT_PUBLIC_PER_MIN"])
    d = body()
    msg = str(d.get("message", ""))[:1000]
    bot = Receptionist(d.get("session_id"))
    if d.get("language") in market.current().languages:
        bot.lang = d["language"]  # the language the visitor picked on the page; the message can still switch it
    return jsonify(bot.handle(msg))


@bp.get("/ai/receptionist/<session_id>/history")
@roles_required("receptionist", "nurse", "doctor")
def chat_history(session_id):
    return jsonify(db.query("SELECT sender, message, intent, ts FROM chat_messages WHERE session_id = ? ORDER BY id",
                            (session_id,)))


@bp.post("/ai/triage")
def ai_triage():
    rate_limit("public_ai", current_app.config["RATE_LIMIT_PUBLIC_PER_MIN"])
    d = body()
    require(d, "symptoms")
    return jsonify(triage(d["symptoms"], age=d.get("age"), pregnant=bool(d.get("pregnant")), lang=d.get("lang", "en")))


@bp.post("/ai/ask")
def ask():
    rate_limit("public_ai", current_app.config["RATE_LIMIT_PUBLIC_PER_MIN"])
    d = body()
    require(d, "question")
    return jsonify(rag.answer(str(d["question"])[:500], market.knowledge_dir()))


# ------------------------------------------------------------ staff-facing
@bp.get("/ai/kb/search")
@roles_required()
def kb_search():
    kb = rag.get_kb(market.knowledge_dir())
    return jsonify(kb.search(request.args.get("q", ""), k=request.args.get("k", 5, type=int)))


@bp.get("/ai/kb/documents")
@roles_required("admin")
def kb_docs():
    return jsonify(db.query("SELECT id, title, language, source, created_at FROM kb_documents ORDER BY id DESC"))


@bp.post("/ai/kb/documents")
@roles_required("admin")
def kb_add():
    block_in_demo("Editing the knowledge base")
    d = body()
    require(d, "title", "content")
    did = db.insert("kb_documents", {"title": d["title"], "content": d["content"], "language": d.get("language", "en")})
    rag.get_kb(market.knowledge_dir(), refresh=True)
    audit("create", "kb_document", did)
    return jsonify({"id": did, "chunks": len(rag.get_kb(market.knowledge_dir()).chunks)}), 201


@bp.delete("/ai/kb/documents/<int:did>")
@roles_required("admin")
def kb_delete(did):
    block_in_demo("Editing the knowledge base")
    db.execute("DELETE FROM kb_documents WHERE id = ?", (did,))
    rag.get_kb(market.knowledge_dir(), refresh=True)
    audit("delete", "kb_document", did)
    return jsonify({"ok": True})


@bp.post("/ai/icd10")
@roles_required("doctor", "nurse", "billing")
def icd10():
    d = body()
    require(d, "text")
    return jsonify(suggest_icd10(d["text"], limit=d.get("limit", 5)))


@bp.post("/ai/drug-check")
@roles_required("doctor", "nurse", "pharmacist")
def drug_check():
    d = body()
    require(d, "generics")
    return jsonify(check_prescription(d["generics"], d.get("allergies", ""), d.get("current_meds", [])))


@bp.get("/ai/no-show/<int:aid>")
@roles_required("receptionist", "nurse", "doctor")
def no_show(aid):
    appt = db.query("SELECT * FROM appointments WHERE id = ?", (aid,), one=True)
    if not appt:
        raise ApiError("Appointment not found", 404)
    patient = db.query("SELECT * FROM patients WHERE id = ?", (appt["patient_id"],), one=True)
    return jsonify(services.no_show_risk_for(patient, appt["start_time"]))


@bp.get("/dashboard")
@roles_required()
def dashboard():
    today = date.today().isoformat()
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    now = datetime.now().isoformat(timespec="minutes")
    appts = db.query("SELECT status, COUNT(*) AS n FROM appointments WHERE start_time >= ? AND start_time < ? GROUP BY status",
                     (today, tomorrow))
    high_risk = db.query(
        "SELECT a.id, a.start_time, a.no_show_risk, p.first_name || ' ' || p.last_name AS patient_name, p.phone, "
        "s.full_name AS doctor_name FROM appointments a JOIN patients p ON p.id = a.patient_id "
        "JOIN staff s ON s.id = a.doctor_id WHERE a.status='booked' AND a.start_time >= ? AND a.no_show_risk >= 0.25 "
        "ORDER BY a.no_show_risk DESC LIMIT 10", (now,))
    beds = db.query("SELECT status, COUNT(*) AS n FROM beds GROUP BY status")
    low_stock = db.query("SELECT id, name, stock_qty, reorder_level FROM medicines WHERE stock_qty <= reorder_level "
                         "ORDER BY stock_qty LIMIT 10")
    expiring = db.query("SELECT id, name, expiry_date FROM medicines WHERE expiry_date <= date('now','+60 days') "
                        "ORDER BY expiry_date LIMIT 10")
    revenue = db.query("SELECT COALESCE(SUM(amount),0) AS total FROM payments WHERE paid_at >= ?", (today,), one=True)
    outstanding = db.query("SELECT COALESCE(SUM(total - paid_amount),0) AS total FROM invoices WHERE status IN "
                           "('issued','partially_paid')", one=True)
    licences = db.query("SELECT id, full_name, license_expiry FROM staff WHERE active=1 AND license_expiry IS NOT NULL "
                        "AND license_expiry <= date('now','+60 days') ORDER BY license_expiry")
    by_dept = db.query(
        "SELECT d.name_en AS department, COUNT(a.id) AS n FROM appointments a JOIN departments d ON d.id = a.department_id "
        "WHERE a.start_time >= ? AND a.start_time < ? GROUP BY d.id ORDER BY n DESC", (today, tomorrow))
    ai_bookings = db.query("SELECT COUNT(*) AS n FROM appointments WHERE source='ai_receptionist' AND booked_at >= ?",
                           (today,), one=True)["n"]
    return jsonify({
        "facility": current_app.config["FACILITY_NAME"],
        "today": today,
        "appointments_today": {r["status"]: r["n"] for r in appts},
        "appointments_by_department": by_dept,
        "high_no_show_risk": high_risk,
        "beds": {r["status"]: r["n"] for r in beds},
        "low_stock": low_stock,
        "expiring_medicines": expiring,
        "revenue_today_aed": round(revenue["total"], 2),
        "outstanding_aed": round(outstanding["total"], 2),
        "licence_alerts": licences,
        "ai_bookings_today": ai_bookings,
        "counts": {
            "patients": db.query("SELECT COUNT(*) AS n FROM patients", one=True)["n"],
            "doctors": db.query("SELECT COUNT(*) AS n FROM staff WHERE role='doctor' AND active=1", one=True)["n"],
            "admitted": db.query("SELECT COUNT(*) AS n FROM admissions WHERE status='admitted'", one=True)["n"],
        },
    })

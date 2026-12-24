"""Lab & radiology: test master, orders, sample collection, results with H/L/critical flags, verification.

Flow: doctor orders -> (OPD: invoice raised, patient pays; IPD: posted to the running bill)
-> nurse/phlebotomist collects the sample (sample ID on the tube) -> technician enters results
-> pathologist/radiologist verifies -> report can be printed and an SMS goes to the patient.
"""
from datetime import datetime

from flask import Blueprint, g, jsonify, request

from .. import db, ipd, market, services
from ..auth import CLINICAL, ApiError, audit, roles_required
from ..integrations import sms
from ..utils import body, filter_value, get_or_404, pick, require

bp = Blueprint("lab", __name__, url_prefix="/api/lab")
TEST_FIELDS = ("code", "name", "category", "sample_type", "unit", "ref_low", "ref_high", "ref_text", "critical_low",
               "critical_high", "price", "tat_hours", "sac_code")


def flag_for(test, value):
    """'LL'/'HH' = critical (call the doctor now), 'L'/'H' = outside the reference range, '' = normal."""
    if value is None:
        return None
    if test["critical_low"] is not None and value < test["critical_low"]:
        return "LL"
    if test["critical_high"] is not None and value > test["critical_high"]:
        return "HH"
    if test["ref_low"] is not None and value < test["ref_low"]:
        return "L"
    if test["ref_high"] is not None and value > test["ref_high"]:
        return "H"
    return ""


def get_order(oid):
    o = db.query("SELECT o.*, p.first_name || ' ' || p.last_name AS patient_name, p.mrn, p.gender, p.dob, p.phone, "
                 "p.preferred_language, s.full_name AS doctor_name FROM lab_orders o JOIN patients p ON p.id = o.patient_id "
                 "LEFT JOIN staff s ON s.id = o.doctor_id WHERE o.id = ?", (oid,), one=True)
    if not o:
        raise ApiError("Lab order not found", 404)
    o["items"] = db.query("SELECT i.*, t.code, t.name, t.category, t.unit, t.ref_low, t.ref_high, t.ref_text, "
                          "t.sample_type, t.price FROM lab_order_items i JOIN lab_tests t ON t.id = i.test_id "
                          "WHERE i.order_id = ? ORDER BY i.id", (oid,))
    o["critical"] = [i["name"] for i in o["items"] if i["flag"] in ("LL", "HH")]
    return o


@bp.get("/tests")
@roles_required()
def tests():
    sql, args = "SELECT * FROM lab_tests WHERE 1=1", []
    if request.args.get("category"):
        sql += " AND category = ?"
        args.append(request.args["category"])
    if request.args.get("q"):
        sql += " AND (name LIKE ? OR code LIKE ?)"
        args += [f"%{request.args['q']}%"] * 2
    return jsonify(db.query(sql + " ORDER BY category, name", args))


@bp.post("/tests")
@roles_required("admin")
def add_test():
    d = body()
    require(d, "code", "name", "price")
    tid = db.insert("lab_tests", pick(d, TEST_FIELDS))
    return jsonify(get_or_404("lab_tests", tid)), 201


def _next_order_no():
    n = db.query("SELECT COUNT(*) AS n FROM lab_orders", one=True)["n"] + 1
    return f"LAB-{datetime.now():%Y}-{n:06d}"


@bp.post("/orders")
@roles_required("doctor")
def create_order():
    d = body()
    require(d, "patient_id")
    patient = get_or_404("patients", d["patient_id"], "Patient")
    tests_ = []
    for tid in d.get("test_ids") or []:
        tests_.append(get_or_404("lab_tests", tid, "Lab test"))
    for code in d.get("test_codes") or []:
        t = db.query("SELECT * FROM lab_tests WHERE code = ?", (code,), one=True)
        if not t:
            raise ApiError(f"Unknown test code {code}", 422)
        tests_.append(t)
    if not tests_:
        raise ApiError("Order at least one test (test_ids or test_codes)", 422)
    if d.get("priority", "routine") not in ("routine", "urgent", "stat"):
        raise ApiError("priority must be routine, urgent or stat", 422)
    adm = db.query("SELECT id FROM admissions WHERE patient_id = ? AND status = 'admitted'", (patient["id"],), one=True)
    doctor_id = d.get("doctor_id") or g.user.get("staff_id")
    oid = db.insert("lab_orders", {
        "order_no": _next_order_no(), "patient_id": patient["id"], "doctor_id": doctor_id,
        "admission_id": adm["id"] if adm else None, "encounter_id": d.get("encounter_id"),
        "priority": d.get("priority", "routine"), "clinical_notes": d.get("clinical_notes"),
        "ordered_at": ipd.now_iso()}, commit=False)
    for t in tests_:
        db.insert("lab_order_items", {"order_id": oid, "test_id": t["id"]}, commit=False)
    db.get_db().commit()
    sac = services.SAC_HEALTH if market.current().code == "IN" else None
    lines = [{"item_type": "lab", "code": t["code"], "description": f"{'Radiology' if t['category'] == 'radiology' else 'Lab'}: {t['name']}",
              "quantity": 1, "unit_price": t["price"], "vat_rate": 0.0, "hsn_sac": t.get("sac_code") or sac} for t in tests_]
    if adm:
        for ln in lines:
            line = services.build_line(ln)
            db.insert("admission_charges", {**line, "admission_id": adm["id"], "source": "lab",
                                            "posted_by": g.user.get("username"), "posted_at": ipd.now_iso()})
    elif d.get("create_invoice", True):
        inv = services.create_invoice(patient["id"], lines=lines, encounter_id=d.get("encounter_id"))
        db.update("lab_orders", oid, {"invoice_id": inv["id"]})
    audit("create", "lab_order", oid, detail=",".join(t["code"] for t in tests_))
    return jsonify(get_order(oid)), 201


@bp.get("/orders")
@roles_required(*CLINICAL, "lab")
def list_orders():
    sql = ("SELECT o.*, p.first_name || ' ' || p.last_name AS patient_name, p.mrn FROM lab_orders o "
           "JOIN patients p ON p.id = o.patient_id WHERE 1=1")
    args = []
    for f in ("status", "patient_id", "admission_id", "priority"):
        if request.args.get(f):
            sql += f" AND o.{f} = ?"
            args.append(filter_value(f))
    rows = db.query(sql + " ORDER BY CASE o.priority WHEN 'stat' THEN 0 WHEN 'urgent' THEN 1 ELSE 2 END, o.id DESC LIMIT 200",
                    args)
    return jsonify(rows)


@bp.get("/orders/<int:oid>")
@roles_required(*CLINICAL, "lab")
def order(oid):
    audit("read", "lab_order", oid)
    return jsonify(get_order(oid))


@bp.post("/orders/<int:oid>/collect")
@roles_required("nurse", "lab")
def collect(oid):
    o = get_or_404("lab_orders", oid, "Lab order")
    if o["status"] != "ordered":
        raise ApiError(f"Order is {o['status']}", 409)
    sample = body().get("sample_id") or f"S{datetime.now():%y%m%d}-{oid:05d}"
    db.update("lab_orders", oid, {"status": "collected", "sample_id": sample, "collected_at": ipd.now_iso()})
    audit("collect", "lab_order", oid, detail=sample)
    return jsonify(get_order(oid))


@bp.post("/orders/<int:oid>/results")
@roles_required("lab")
def results(oid):
    o = get_or_404("lab_orders", oid, "Lab order")
    if o["status"] not in ("collected", "resulted"):
        raise ApiError("Collect the sample before entering results" if o["status"] == "ordered"
                       else f"Order is {o['status']}", 409)
    d = body()
    require(d, "results")
    items = {i["id"]: i for i in db.query("SELECT * FROM lab_order_items WHERE order_id = ?", (oid,))}
    by_test = {i["test_id"]: i for i in items.values()}
    for r in d["results"]:
        item = items.get(r.get("item_id")) or by_test.get(r.get("test_id"))
        if not item:
            raise ApiError("Result for a test that is not on this order", 422, {"result": r})
        test = get_or_404("lab_tests", item["test_id"])
        value = r.get("value")
        if value not in (None, ""):
            try:
                value = float(value)
            except (TypeError, ValueError):
                raise ApiError(f"{test['name']}: value must be a number (use 'text' for descriptive results)", 422)
        else:
            value = None
        if value is None and not r.get("text"):
            raise ApiError(f"{test['name']}: give a value or text", 422)
        db.update("lab_order_items", item["id"], {"result_value": value, "result_text": r.get("text"),
                                                  "flag": flag_for(test, value), "resulted_at": ipd.now_iso()},
                  commit=False)
    db.get_db().commit()
    pending = db.query("SELECT COUNT(*) AS n FROM lab_order_items WHERE order_id = ? AND result_value IS NULL "
                       "AND result_text IS NULL", (oid,), one=True)["n"]
    if not pending:
        db.update("lab_orders", oid, {"status": "resulted", "resulted_at": ipd.now_iso()})
    out = get_order(oid)
    if out["critical"]:
        audit("critical_result", "lab_order", oid, detail=",".join(out["critical"]))
        out["alert"] = (f"CRITICAL value for {', '.join(out['critical'])}: inform {out['doctor_name'] or 'the doctor'} "
                        "now and record who was told")
    audit("results", "lab_order", oid)
    return jsonify(out)


@bp.post("/orders/<int:oid>/verify")
@roles_required("lab", "doctor")
def verify(oid):
    o = get_or_404("lab_orders", oid, "Lab order")
    if o["status"] != "resulted":
        raise ApiError("All results must be entered before verification" if o["status"] in ("ordered", "collected")
                       else f"Order is {o['status']}", 409)
    db.update("lab_orders", oid, {"status": "verified", "verified_at": ipd.now_iso(),
                                  "verified_by": g.user.get("full_name") or g.user.get("username")})
    out = get_order(oid)
    if out.get("phone"):
        out["sms"] = sms.send(out["phone"], "lab_ready", sms.lang_for(out), order=out["order_no"])["status"]
    audit("verify", "lab_order", oid)
    return jsonify(out)


@bp.post("/orders/<int:oid>/cancel")
@roles_required("doctor", "lab")
def cancel(oid):
    o = get_or_404("lab_orders", oid, "Lab order")
    if o["status"] in ("resulted", "verified", "cancelled"):
        raise ApiError(f"Order is {o['status']}", 409)
    db.update("lab_orders", oid, {"status": "cancelled"})
    if o["invoice_id"]:  # OPD: void the lab invoice if nothing was paid yet (else the desk refunds it)
        inv = db.query("SELECT * FROM invoices WHERE id = ?", (o["invoice_id"],), one=True)
        if inv and not inv["paid_amount"] and inv["status"] == "issued":
            db.update("invoices", inv["id"], {"status": "void"})
    audit("cancel", "lab_order", oid, detail=body().get("reason"))
    return jsonify(get_order(oid))

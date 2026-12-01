import json

from flask import Blueprint, g, jsonify, request

from .. import db, services
from ..ai.clinical import check_prescription, forecast_stock
from ..auth import ApiError, audit, roles_required
from ..utils import body, get_or_404, pick, require, filter_value

bp = Blueprint("pharmacy", __name__, url_prefix="/api/pharmacy")
MED_FIELDS = ("code", "name", "generic_name", "form", "strength", "unit_price", "stock_qty", "reorder_level",
              "expiry_date", "mohap_registered", "controlled")


@bp.get("/medicines")
@roles_required()
def list_medicines():
    sql, args = "SELECT * FROM medicines WHERE 1=1", []
    if request.args.get("q"):
        sql += " AND (name LIKE ? OR generic_name LIKE ? OR code LIKE ?)"
        args += [f"%{request.args['q']}%"] * 3
    if request.args.get("low_stock") == "1":
        sql += " AND stock_qty <= reorder_level"
    return jsonify(db.query(sql + " ORDER BY name", args))


@bp.post("/medicines")
@roles_required("pharmacist")
def add_medicine():
    d = body()
    require(d, "code", "name", "generic_name", "unit_price")
    mid = db.insert("medicines", pick(d, MED_FIELDS))
    if d.get("stock_qty"):
        db.insert("stock_movements", {"medicine_id": mid, "change": int(d["stock_qty"]), "reason": "opening stock"})
    audit("create", "medicine", mid)
    return jsonify(db.query("SELECT * FROM medicines WHERE id = ?", (mid,), one=True)), 201


@bp.post("/medicines/<int:mid>/stock")
@roles_required("pharmacist")
def adjust_stock(mid):
    med = get_or_404("medicines", mid, "Medicine")
    d = body()
    require(d, "change", "reason")
    change = int(d["change"])
    if med["stock_qty"] + change < 0:
        raise ApiError("Stock cannot go negative", 409)
    db.execute("UPDATE medicines SET stock_qty = stock_qty + ? WHERE id = ?", (change, mid), commit=False)
    db.insert("stock_movements", {"medicine_id": mid, "change": change, "reason": d["reason"]})
    if d.get("expiry_date"):
        db.update("medicines", mid, {"expiry_date": d["expiry_date"]})
    audit("stock_adjust", "medicine", mid, detail=f"{change} {d['reason']}")
    return jsonify(db.query("SELECT * FROM medicines WHERE id = ?", (mid,), one=True))


@bp.get("/forecast")
@roles_required("pharmacist")
def forecast():
    out = []
    for m in db.query("SELECT * FROM medicines"):
        mv = db.query("SELECT change, ts FROM stock_movements WHERE medicine_id = ?", (m["id"],))
        out.append(forecast_stock(m, mv))
    out.sort(key=lambda r: (not r["needs_reorder"], r["days_of_cover"] if r["days_of_cover"] is not None else 1e9))
    return jsonify(out)


@bp.post("/check")
@roles_required("doctor", "pharmacist", "nurse")
def safety_check():
    d = body()
    require(d, "patient_id", "medicine_ids")
    return jsonify(_check(d["patient_id"], d["medicine_ids"]))


def _check(patient_id, medicine_ids):
    patient = get_or_404("patients", patient_id, "Patient")
    meds = [get_or_404("medicines", mid, "Medicine") for mid in medicine_ids]
    current = db.query(
        "SELECT DISTINCT m.generic_name FROM prescriptions p JOIN prescription_items pi ON pi.prescription_id = p.id "
        "JOIN medicines m ON m.id = pi.medicine_id WHERE p.patient_id = ? AND p.status IN ('pending','dispensed') "
        "AND p.created_at >= datetime('now', '-30 days')", (patient_id,))
    return check_prescription([m["generic_name"] for m in meds], patient.get("allergies") or "",
                              [c["generic_name"] for c in current])


@bp.post("/prescriptions")
@roles_required("doctor")
def prescribe():
    d = body()
    require(d, "patient_id", "items")
    items = d["items"]
    for it in items:
        require(it, "medicine_id")
    doctor_id = d.get("doctor_id") or g.user.get("staff_id")
    if not doctor_id:
        raise ApiError("doctor_id required (your user is not linked to a staff record)", 422)
    warnings = _check(d["patient_id"], [it["medicine_id"] for it in items])
    blocking = [w for w in warnings if w["severity"] == "contraindicated"]
    if blocking and not d.get("override_reason"):
        raise ApiError("Prescription blocked by safety check; provide override_reason to proceed", 409,
                       {"warnings": warnings})
    rx_id = db.insert("prescriptions", {
        "patient_id": d["patient_id"], "doctor_id": doctor_id,
        "encounter_id": d.get("encounter_id"),
        "warnings": json.dumps({"warnings": warnings, "override_reason": d.get("override_reason")}) if warnings else None,
    }, commit=False)
    for it in items:
        db.insert("prescription_items", {"prescription_id": rx_id, **pick(it, ("medicine_id", "dose", "frequency",
                                                                                "duration_days", "quantity"))}, commit=False)
    db.get_db().commit()
    audit("create", "prescription", rx_id, detail=f"patient={d['patient_id']} warnings={len(warnings)}")
    return jsonify({**_get_rx(rx_id), "warnings": warnings}), 201


def _get_rx(rx_id):
    rx = get_or_404("prescriptions", rx_id, "Prescription")
    rx["items"] = db.query("SELECT pi.*, m.name, m.strength, m.unit_price, m.stock_qty FROM prescription_items pi "
                           "JOIN medicines m ON m.id = pi.medicine_id WHERE pi.prescription_id = ?", (rx_id,))
    return rx


@bp.get("/prescriptions")
@roles_required("doctor", "pharmacist", "nurse")
def list_rx():
    sql, args = ("SELECT p.*, pt.first_name || ' ' || pt.last_name AS patient_name, pt.mrn FROM prescriptions p "
                 "JOIN patients pt ON pt.id = p.patient_id WHERE 1=1"), []
    for f in ("status", "patient_id"):
        if request.args.get(f):
            sql += f" AND p.{f} = ?"
            args.append(filter_value(f))
    return jsonify(db.query(sql + " ORDER BY p.id DESC LIMIT 200", args))


@bp.get("/prescriptions/<int:rx_id>")
@roles_required("doctor", "pharmacist", "nurse")
def get_rx(rx_id):
    audit("read", "prescription", rx_id)
    return jsonify(_get_rx(rx_id))


@bp.post("/prescriptions/<int:rx_id>/dispense")
@roles_required("pharmacist")
def dispense(rx_id):
    rx = _get_rx(rx_id)
    if rx["status"] != "pending":
        raise ApiError(f"Prescription is {rx['status']}", 409)
    short = [i["name"] for i in rx["items"] if i["stock_qty"] < (i["quantity"] or 1)]
    if short:
        raise ApiError("Insufficient stock", 409, {"items": short})
    for i in rx["items"]:
        q = i["quantity"] or 1
        db.execute("UPDATE medicines SET stock_qty = stock_qty - ? WHERE id = ?", (q, i["medicine_id"]), commit=False)
        db.insert("stock_movements", {"medicine_id": i["medicine_id"], "change": -q, "reason": f"dispensed rx#{rx_id}"},
                  commit=False)
    db.execute("UPDATE prescriptions SET status = 'dispensed' WHERE id = ?", (rx_id,))
    invoice = None
    if body().get("create_invoice", True):
        invoice = services.create_invoice(rx["patient_id"], [{"medicine_id": i["medicine_id"], "quantity": i["quantity"] or 1}
                                                              for i in rx["items"]], encounter_id=rx["encounter_id"])
    audit("dispense", "prescription", rx_id)
    return jsonify({"prescription": _get_rx(rx_id), "invoice": invoice})

import json
import re
from datetime import date, timedelta

from flask import Blueprint, g, jsonify, request

from .. import db, ipd, market, services
from ..ai.clinical import check_prescription, forecast_stock
from ..auth import ApiError, audit, roles_required
from ..utils import body, get_or_404, pick, require, filter_value

bp = Blueprint("pharmacy", __name__, url_prefix="/api/pharmacy")
MED_FIELDS = ("code", "name", "generic_name", "form", "strength", "unit_price", "stock_qty", "reorder_level",
              "expiry_date", "mohap_registered", "controlled", "hsn_code", "schedule", "tax_rate")
SCHEDULES = ("OTC", "G", "H", "H1", "X")
REGISTER_SCHEDULES = ("H1", "X")  # Drugs Rules 1945: keep a register with patient and prescriber details
FOOD_TIMING = ("before", "after", "with", "empty_stomach", "bedtime", "any")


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
    if d.get("schedule") and d["schedule"] not in SCHEDULES:
        raise ApiError("schedule must be one of " + ", ".join(SCHEDULES), 422)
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
    if _has_batches(mid):
        # Batch-tracked: adjust a specific batch (breakage, expiry write-off, return to supplier, stock count)
        require(d, "batch_id")
        batch = db.query("SELECT * FROM medicine_batches WHERE id = ? AND medicine_id = ?", (d["batch_id"], mid), one=True)
        if not batch:
            raise ApiError("Batch not found for this medicine", 404)
        if batch["qty"] + change < 0:
            raise ApiError("Stock cannot go negative", 409)
        db.execute("UPDATE medicine_batches SET qty = qty + ? WHERE id = ?", (change, batch["id"]), commit=False)
        db.insert("stock_movements", {"medicine_id": mid, "change": change, "reason": d["reason"],
                                      "batch_id": batch["id"]}, commit=False)
        _sync_stock(mid)
        db.get_db().commit()
        audit("stock_adjust", "medicine", mid, detail=f"{change} {d['reason']} batch={batch['batch_no']}")
        return jsonify(db.query("SELECT * FROM medicines WHERE id = ?", (mid,), one=True))
    if med["stock_qty"] + change < 0:
        raise ApiError("Stock cannot go negative", 409)
    db.execute("UPDATE medicines SET stock_qty = stock_qty + ? WHERE id = ?", (change, mid), commit=False)
    db.insert("stock_movements", {"medicine_id": mid, "change": change, "reason": d["reason"]})
    if d.get("expiry_date"):
        db.update("medicines", mid, {"expiry_date": d["expiry_date"]})
    audit("stock_adjust", "medicine", mid, detail=f"{change} {d['reason']}")
    return jsonify(db.query("SELECT * FROM medicines WHERE id = ?", (mid,), one=True))


# ------------------------------------------------------------------ batches (MRP, expiry, FEFO)
def _has_batches(mid):
    return bool(db.query("SELECT 1 AS x FROM medicine_batches WHERE medicine_id = ? LIMIT 1", (mid,), one=True))


def usable_stock(med):
    if _has_batches(med["id"]):
        return sum(b["qty"] for b in services.fefo_batches(med["id"]))
    return med["stock_qty"]


def _sync_stock(mid):
    total = db.query("SELECT COALESCE(SUM(qty), 0) AS q FROM medicine_batches WHERE medicine_id = ?", (mid,), one=True)["q"]
    nearest = db.query("SELECT MIN(expiry_date) AS e FROM medicine_batches WHERE medicine_id = ? AND qty > 0", (mid,),
                       one=True)["e"]
    db.update("medicines", mid, {"stock_qty": int(total), "expiry_date": nearest}, commit=False)


@bp.get("/medicines/<int:mid>/batches")
@roles_required("pharmacist", "doctor", "nurse")
def list_batches(mid):
    get_or_404("medicines", mid, "Medicine")
    rows = db.query("SELECT * FROM medicine_batches WHERE medicine_id = ? ORDER BY expiry_date, id", (mid,))
    today = date.today().isoformat()
    for r in rows:
        r["expired"] = r["expiry_date"] < today
    return jsonify(rows)


@bp.post("/medicines/<int:mid>/batches")
@roles_required("pharmacist")
def receive_batch(mid):
    """Goods received: batch number, expiry, MRP (printed on the strip, GST-inclusive in India), quantity."""
    get_or_404("medicines", mid, "Medicine")
    d = body()
    require(d, "batch_no", "expiry_date", "mrp", "qty")
    try:
        exp = date.fromisoformat(str(d["expiry_date"])[:10])
    except ValueError:
        raise ApiError("expiry_date must be YYYY-MM-DD", 422)
    if exp < date.today():
        raise ApiError("Batch is already expired", 422)
    qty, mrp = int(d["qty"]), float(d["mrp"])
    if qty <= 0 or mrp <= 0:
        raise ApiError("qty and mrp must be positive", 422)
    if d.get("purchase_price") is not None and float(d["purchase_price"]) > mrp:
        raise ApiError("purchase_price cannot exceed MRP", 422)
    batch_no = str(d["batch_no"]).strip().upper()
    existing = db.query("SELECT * FROM medicine_batches WHERE medicine_id = ? AND batch_no = ?", (mid, batch_no), one=True)
    if existing:
        if existing["expiry_date"] != exp.isoformat() or abs(existing["mrp"] - mrp) > 0.001:
            raise ApiError("This batch number already exists with a different expiry or MRP", 409)
        db.execute("UPDATE medicine_batches SET qty = qty + ? WHERE id = ?", (qty, existing["id"]), commit=False)
        bid = existing["id"]
    else:
        bid = db.insert("medicine_batches", {"medicine_id": mid, "batch_no": batch_no, "expiry_date": exp.isoformat(),
                                             "mrp": mrp, "purchase_price": d.get("purchase_price"), "qty": qty,
                                             "supplier": d.get("supplier"), "received_at": ipd.now_iso()}, commit=False)
    db.insert("stock_movements", {"medicine_id": mid, "change": qty, "reason": f"received batch {batch_no}",
                                  "batch_id": bid}, commit=False)
    _sync_stock(mid)
    db.get_db().commit()
    audit("receive_batch", "medicine", mid, detail=f"{batch_no} x{qty}")
    return jsonify(db.query("SELECT * FROM medicine_batches WHERE id = ?", (bid,), one=True)), 201


@bp.get("/expiry")
@roles_required("pharmacist")
def expiry_report():
    """Batches expiring within `days` (default 90) and expired batches still on the shelf."""
    days = int(request.args.get("days", 90))
    today = date.today()
    rows = db.query("SELECT b.*, m.code, m.name, m.strength FROM medicine_batches b JOIN medicines m ON m.id = b.medicine_id "
                    "WHERE b.qty > 0 AND b.expiry_date <= ? ORDER BY b.expiry_date",
                    ((today + timedelta(days=days)).isoformat(),))
    for r in rows:
        r["days_left"] = (date.fromisoformat(r["expiry_date"]) - today).days
        r["expired"] = r["days_left"] < 0
        r["value_at_mrp"] = round(r["qty"] * r["mrp"], 2)
    return jsonify({"days": days, "expired": [r for r in rows if r["expired"]],
                    "expiring": [r for r in rows if not r["expired"]]})


@bp.get("/schedule-register")
@roles_required("pharmacist", "admin")
def schedule_register():
    """Schedule H1 / X register: date, drug, batch, quantity, patient name & address, prescriber."""
    start = request.args.get("from") or date.today().replace(day=1).isoformat()
    end = request.args.get("to") or "9999"
    sql, args = "SELECT * FROM schedule_register WHERE ts >= ? AND ts <= ?", [start, end + " 23:59:59"]
    if request.args.get("schedule"):
        sql += " AND schedule = ?"
        args.append(request.args["schedule"])
    audit("read", "schedule_register")
    return jsonify(db.query(sql + " ORDER BY ts, id", args))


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
        _normalise_item(it)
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
        db.insert("prescription_items", {"prescription_id": rx_id, **pick(it, (
            "medicine_id", "dose", "frequency", "duration_days", "quantity", "dose_pattern", "food_timing",
            "instructions"))}, commit=False)
    db.get_db().commit()
    audit("create", "prescription", rx_id, detail=f"patient={d['patient_id']} warnings={len(warnings)}")
    return jsonify({**_get_rx(rx_id), "warnings": warnings}), 201


PATTERN_RE = re.compile(r"^\s*(\d+(?:\.\d+)?|½)\s*-\s*(\d+(?:\.\d+)?|½)\s*-\s*(\d+(?:\.\d+)?|½)"
                        r"(?:\s*-\s*(\d+(?:\.\d+)?|½))?\s*$")


def parse_pattern(pattern):
    """'1-0-1' -> [1, 0, 1] (morning-afternoon-night; an optional 4th slot is bedtime). None if not a pattern."""
    m = PATTERN_RE.match(str(pattern or ""))
    if not m:
        return None
    return [0.5 if g_ == "½" else float(g_) for g_ in m.groups() if g_ is not None]


def _normalise_item(it):
    """Indian prescriptions use a dose pattern (1-0-1) plus before/after food; work out frequency and quantity."""
    if it.get("food_timing") and it["food_timing"] not in FOOD_TIMING:
        raise ApiError("food_timing must be one of " + ", ".join(FOOD_TIMING), 422)
    if not it.get("dose_pattern"):
        return
    slots = parse_pattern(it["dose_pattern"])
    if not slots or sum(slots) <= 0:
        raise ApiError("dose_pattern must look like 1-0-1 (morning-afternoon-night)", 422)
    it["dose_pattern"] = "-".join(("½" if x == 0.5 else str(int(x)) if x == int(x) else str(x)) for x in slots)
    per_day = sum(slots)
    it.setdefault("frequency", {1: "once daily (OD)", 2: "twice daily (BD)", 3: "three times daily (TDS)",
                                4: "four times daily (QID)"}.get(int(per_day), f"{per_day:g} times daily"))
    if not it.get("quantity") and it.get("duration_days"):
        med = get_or_404("medicines", it["medicine_id"], "Medicine")
        if (med.get("form") or "").lower() in ("tablet", "capsule", ""):
            it["quantity"] = int(-(-per_day * int(it["duration_days"]) // 1))


def _get_rx(rx_id):
    rx = get_or_404("prescriptions", rx_id, "Prescription")
    pt = db.query("SELECT first_name, last_name, mrn, allergies FROM patients WHERE id = ?", (rx["patient_id"],), one=True)
    rx["patient_name"] = f"{pt['first_name']} {pt['last_name']}" if pt else None
    rx["patient_allergies"] = pt["allergies"] if pt else None
    rx["items"] = db.query("SELECT pi.*, m.name, m.generic_name, m.strength, m.form, m.unit_price, m.stock_qty, m.schedule "
                           "FROM prescription_items pi "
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


def _allocate(med, qty):
    """FEFO: take from the batch that expires first; expired batches are never used."""
    if not _has_batches(med["id"]):
        return [(None, qty)]
    left, out = qty, []
    for b in services.fefo_batches(med["id"]):
        take = min(left, b["qty"])
        out.append((b, take))
        left -= take
        if left <= 0:
            return out
    return None


@bp.post("/prescriptions/<int:rx_id>/dispense")
@roles_required("pharmacist")
def dispense(rx_id):
    rx = _get_rx(rx_id)
    if rx["status"] != "pending":
        raise ApiError(f"Prescription is {rx['status']}", 409)
    d = body()
    plans, short = [], []
    for i in rx["items"]:
        med = get_or_404("medicines", i["medicine_id"], "Medicine")
        alloc = _allocate(med, i["quantity"] or 1)
        if alloc is None or (alloc[0][0] is None and med["stock_qty"] < (i["quantity"] or 1)):
            short.append(i["name"])
        plans.append((i, med, alloc))
    if short:
        raise ApiError("Insufficient unexpired stock", 409, {"items": short})
    patient = get_or_404("patients", rx["patient_id"], "Patient")
    prescriber = db.query("SELECT full_name, license_no FROM staff WHERE id = ?", (rx["doctor_id"],), one=True) or {}
    lines = []
    for i, med, alloc in plans:
        for batch, q in alloc:
            if batch:
                db.execute("UPDATE medicine_batches SET qty = qty - ? WHERE id = ?", (q, batch["id"]), commit=False)
            else:
                db.execute("UPDATE medicines SET stock_qty = stock_qty - ? WHERE id = ?", (q, med["id"]), commit=False)
            db.insert("stock_movements", {"medicine_id": med["id"], "change": -q, "reason": f"dispensed rx#{rx_id}",
                                          "batch_id": batch["id"] if batch else None}, commit=False)
            if (med.get("schedule") or "OTC") in REGISTER_SCHEDULES:
                db.insert("schedule_register", {
                    "ts": ipd.now_iso(), "schedule": med["schedule"], "medicine_id": med["id"],
                    "medicine_name": f"{med['name']} {med['strength'] or ''}".strip(),
                    "batch_no": batch["batch_no"] if batch else None, "quantity": q, "patient_id": patient["id"],
                    "patient_name": f"{patient['first_name']} {patient['last_name']}",
                    "patient_address": patient.get("address") or d.get("patient_address"),
                    "prescriber_name": f"{prescriber.get('full_name', '?')} ({prescriber.get('license_no') or 'reg. no. n/a'})",
                    "prescription_id": rx_id}, commit=False)
            lines.append(services.medicine_line(med, q, batch))
        if alloc and alloc[0][0] is not None:
            _sync_stock(med["id"])
    db.execute("UPDATE prescriptions SET status = 'dispensed' WHERE id = ?", (rx_id,))
    invoice, posted = None, []
    adm = db.query("SELECT id FROM admissions WHERE patient_id = ? AND status = 'admitted'", (rx["patient_id"],), one=True)
    if adm and d.get("post_to_admission", True):
        # In-patient: medicines go on the running IPD bill, not a separate invoice
        for ln in lines:
            cid = db.insert("admission_charges", {**ln, "admission_id": adm["id"], "source": "pharmacy",
                                                  "posted_by": g.user.get("username"), "posted_at": ipd.now_iso()})
            posted.append(cid)
    elif d.get("create_invoice", True):
        invoice = services.create_invoice(rx["patient_id"], lines=lines, encounter_id=rx["encounter_id"])
    audit("dispense", "prescription", rx_id)
    return jsonify({"prescription": _get_rx(rx_id), "invoice": invoice,
                    "admission_id": adm["id"] if adm and posted else None, "charges_posted": len(posted),
                    "batches": [{"medicine": ln["description"], "batch_no": ln["batch_no"], "quantity": ln["quantity"]}
                                for ln in lines]})

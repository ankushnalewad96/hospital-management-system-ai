"""IPD billing API: running charges, deposits, interim bill, cashless pre-auth, packages, MLC register."""
from flask import Blueprint, jsonify, request

from .. import db, ipd
from ..auth import CLINICAL, ApiError, audit, roles_required
from ..utils import body, get_or_404, pick, require

bp = Blueprint("ipd", __name__, url_prefix="/api")

DESK = ("billing", "receptionist")


@bp.get("/admissions/<int:aid>/charges")
@roles_required(*CLINICAL, *DESK, "pharmacist", "lab")
def list_charges(aid):
    get_or_404("admissions", aid, "Admission")
    return jsonify(ipd.charges(aid))


@bp.post("/admissions/<int:aid>/charges")
@roles_required(*CLINICAL, "billing", "pharmacist", "lab")
def post_charge(aid):
    d = body()
    charge = ipd.post_charge(aid, d, source=d.get("source", "manual"))
    audit("post_charge", "admission", aid, detail=f"{charge['code'] or charge['description']} x{charge['quantity']}")
    return jsonify(charge), 201


@bp.get("/admissions/<int:aid>/deposits")
@roles_required(*CLINICAL, *DESK)
def deposits(aid):
    get_or_404("admissions", aid, "Admission")
    return jsonify(ipd.deposit_summary(aid))


@bp.post("/admissions/<int:aid>/deposits")
@roles_required(*DESK)
def add_deposit(aid):
    d = body()
    require(d, "amount", "method")
    dep = ipd.add_deposit(aid, d["amount"], d["method"], d.get("reference"), d.get("kind", "deposit"))
    audit(dep["kind"], "admission", aid, detail=f"{dep['amount']} {dep['method']}")
    return jsonify({"entry": dep, "summary": ipd.deposit_summary(aid)}), 201


@bp.get("/admissions/<int:aid>/interim-bill")
@roles_required(*CLINICAL, *DESK)
def interim_bill(aid):
    return jsonify(ipd.interim_bill(aid))


@bp.post("/admissions/<int:aid>/payer")
@roles_required(*DESK)
def set_payer(aid):
    """Self-pay, insurance/TPA, PM-JAY, CGHS... with the insurer for cashless admissions."""
    d = body()
    require(d, "payer")
    if d["payer"] != "self":
        require(d, "insurer_id")
        get_or_404("insurers", d["insurer_id"], "Insurer")
    db.update("admissions", aid, {"payer": d["payer"], "insurer_id": d.get("insurer_id") if d["payer"] != "self" else None})
    audit("set_payer", "admission", aid, detail=d["payer"])
    return jsonify(get_or_404("admissions", aid, "Admission"))


@bp.post("/admissions/<int:aid>/package")
@roles_required(*DESK, "doctor")
def set_package(aid):
    d = body()
    pid = d.get("package_id")
    if pid:
        get_or_404("packages", pid, "Package")
    db.update("admissions", aid, {"package_id": pid or None})
    audit("set_package", "admission", aid, detail=str(pid))
    return jsonify(get_or_404("admissions", aid, "Admission"))


@bp.get("/packages")
@roles_required()
def packages():
    sql, args = "SELECT * FROM packages WHERE 1=1", []
    if request.args.get("scheme"):
        sql += " AND scheme = ?"
        args.append(request.args["scheme"])
    if request.args.get("q"):
        sql += " AND (name LIKE ? OR code LIKE ?)"
        args += [f"%{request.args['q']}%"] * 2
    return jsonify(db.query(sql + " ORDER BY scheme, code", args))


@bp.post("/packages")
@roles_required("admin")
def add_package():
    d = body()
    require(d, "code", "name", "price")
    pid = db.insert("packages", pick(d, ("code", "name", "scheme", "specialty", "price", "includes_days")))
    return jsonify(get_or_404("packages", pid)), 201


@bp.get("/admissions/<int:aid>/preauths")
@roles_required(*CLINICAL, *DESK)
def list_preauths(aid):
    return jsonify(ipd.preauths(aid))


@bp.post("/admissions/<int:aid>/preauths")
@roles_required("billing", "doctor")
def request_preauth(aid):
    d = body()
    require(d, "stage", "requested_amount")
    pa = ipd.request_preauth(aid, d["stage"], d["requested_amount"], d.get("diagnosis"), d.get("icd10_codes"))
    audit("preauth_request", "admission", aid, detail=f"{pa['stage']} {pa['requested_amount']}")
    return jsonify(pa), 201


@bp.post("/preauths/<int:pid>/decision")
@roles_required("billing")
def decide(pid):
    """Record the insurer/TPA reply (entered from their portal, email or letter)."""
    d = body()
    require(d, "status")
    pa = ipd.decide_preauth(pid, d["status"], d.get("approved_amount"), d.get("reference"), d.get("remarks"))
    audit("preauth_decision", "preauth", pid, detail=f"{pa['status']} {pa['approved_amount']}")
    return jsonify(pa)


@bp.get("/preauths")
@roles_required("billing")
def open_preauths():
    status = request.args.get("status")
    sql = ("SELECT pa.*, p.first_name || ' ' || p.last_name AS patient_name, p.mrn, i.name AS insurer_name "
           "FROM preauths pa JOIN admissions a ON a.id = pa.admission_id JOIN patients p ON p.id = a.patient_id "
           "LEFT JOIN insurers i ON i.id = pa.insurer_id")
    if status:
        return jsonify(db.query(sql + " WHERE pa.status = ? ORDER BY pa.id DESC", (status,)))
    return jsonify(db.query(sql + " WHERE pa.status IN ('pending','query') ORDER BY pa.id"))


@bp.post("/admissions/<int:aid>/mlc")
@roles_required("doctor", "nurse")
def mark_mlc(aid):
    """Flag a medico-legal case (accident, assault, poisoning, burns, suicide attempt): police intimation needed."""
    adm = get_or_404("admissions", aid, "Admission")
    d = body()
    if adm["is_mlc"]:
        raise ApiError("Already marked as MLC", 409, {"mlc_number": adm["mlc_number"]})
    db.update("admissions", aid, {"is_mlc": 1, "mlc_number": d.get("mlc_number") or ipd.next_mlc_number(),
                                  "police_station": d.get("police_station")})
    audit("mark_mlc", "admission", aid)
    return jsonify(get_or_404("admissions", aid))


@bp.post("/encounters/<int:eid>/mlc")
@roles_required("doctor", "nurse")
def mark_encounter_mlc(eid):
    enc = get_or_404("encounters", eid, "Encounter")
    if enc["is_mlc"]:
        raise ApiError("Already marked as MLC", 409, {"mlc_number": enc["mlc_number"]})
    db.update("encounters", eid, {"is_mlc": 1, "mlc_number": body().get("mlc_number") or ipd.next_mlc_number()})
    audit("mark_mlc", "encounter", eid)
    return jsonify(get_or_404("encounters", eid))


@bp.get("/mlc-register")
@roles_required("admin", "doctor")
def mlc_register():
    audit("read", "mlc_register")
    return jsonify(ipd.mlc_register(request.args.get("from"), request.args.get("to")))

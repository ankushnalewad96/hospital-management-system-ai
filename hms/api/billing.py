from flask import Blueprint, jsonify, request

from .. import db, services
from ..ai.clinical import precheck_claim, suggest_icd10
from ..auth import ApiError, audit, roles_required
from ..utils import body, get_or_404, paginate, pick, require, filter_value

bp = Blueprint("billing", __name__, url_prefix="/api/billing")
BILLING = ("billing", "receptionist")


@bp.get("/services")
@roles_required()
def list_services():
    return jsonify(db.query("SELECT * FROM services ORDER BY code"))


@bp.post("/services")
@roles_required("admin", "billing")
def add_service():
    d = body()
    require(d, "code", "description", "price")
    if d.get("vat_category", "zero") not in ("zero", "standard", "exempt"):
        raise ApiError("vat_category must be zero, standard or exempt", 422)
    sid = db.insert("services", pick(d, ("code", "description", "price", "vat_category")))
    return jsonify({"id": sid}), 201


@bp.get("/insurers")
@roles_required()
def list_insurers():
    return jsonify(db.query("SELECT * FROM insurers ORDER BY name"))


@bp.post("/insurers")
@roles_required("admin", "billing")
def add_insurer():
    d = body()
    require(d, "name")
    iid = db.insert("insurers", pick(d, ("name", "payer_code", "default_copay_pct", "requires_preauth_over")))
    return jsonify({"id": iid}), 201


@bp.get("/invoices")
@roles_required(*BILLING)
def list_invoices():
    limit, offset = paginate()
    sql = ("SELECT i.*, p.first_name || ' ' || p.last_name AS patient_name, p.mrn, ins.name AS insurer_name "
           "FROM invoices i JOIN patients p ON p.id = i.patient_id LEFT JOIN insurers ins ON ins.id = i.insurer_id WHERE 1=1")
    args = []
    for f in ("patient_id", "status", "claim_status"):
        if request.args.get(f):
            sql += f" AND i.{f} = ?"
            args.append(filter_value(f))
    return jsonify(db.query(sql + " ORDER BY i.id DESC LIMIT ? OFFSET ?", (*args, limit, offset)))


@bp.post("/invoices")
@roles_required(*BILLING)
def create_invoice():
    d = body()
    require(d, "patient_id", "items")
    codes = d.get("icd10_codes")
    if not codes and d.get("encounter_id"):
        enc = db.query("SELECT icd10_codes FROM encounters WHERE id = ?", (d["encounter_id"],), one=True)
        codes = enc and enc["icd10_codes"]
    inv = services.create_invoice(d["patient_id"], d["items"], insurer_id=d.get("insurer_id"),
                                  encounter_id=d.get("encounter_id"), admission_id=d.get("admission_id"),
                                  icd10_codes=codes, use_patient_insurance=d.get("use_patient_insurance", True))
    audit("create", "invoice", inv["id"], detail=f"patient={d['patient_id']} total={inv['total']}")
    return jsonify(inv), 201


@bp.get("/invoices/<int:iid>")
@roles_required(*BILLING)
def get_invoice(iid):
    return jsonify(services.get_invoice(iid))


@bp.post("/invoices/<int:iid>/payments")
@roles_required(*BILLING)
def pay(iid):
    d = body()
    require(d, "amount", "method")
    if d["method"] not in services.PAYMENT_METHODS:
        raise ApiError("Invalid payment method", 422, {"allowed": services.PAYMENT_METHODS})
    if d["method"] in ("upi", "net_banking", "cheque", "bank_transfer") and not d.get("reference"):
        raise ApiError("A reference is required (UPI UTR / transaction / cheque number)", 422)
    inv = services.record_payment(iid, d["amount"], d["method"], d.get("reference"))
    audit("payment", "invoice", iid, detail=f"{d['method']} {d['amount']}")
    return jsonify(inv)


@bp.post("/invoices/<int:iid>/void")
@roles_required("admin", "billing")
def void(iid):
    inv = get_or_404("invoices", iid, "Invoice")
    if inv["paid_amount"] > 0:
        raise ApiError("Cannot void an invoice with payments; issue a refund/credit note instead", 409)
    db.update("invoices", iid, {"status": "void"})
    audit("void", "invoice", iid, detail=body().get("reason"))
    return jsonify(services.get_invoice(iid))


def _claim_context(iid):
    inv = services.get_invoice(iid)
    patient = db.query("SELECT * FROM patients WHERE id = ?", (inv["patient_id"],), one=True)
    insurer = db.query("SELECT * FROM insurers WHERE id = ?", (inv["insurer_id"],), one=True) if inv["insurer_id"] else None
    return inv, patient, insurer


@bp.get("/invoices/<int:iid>/claim-check")
@roles_required(*BILLING)
def claim_check(iid):
    inv, patient, insurer = _claim_context(iid)
    result = precheck_claim(inv, patient, insurer, inv["items"])
    if not inv.get("icd10_codes"):
        text = " ".join(i["description"] for i in inv["items"])
        result["icd10_suggestions"] = suggest_icd10(text)
    return jsonify(result)


@bp.post("/invoices/<int:iid>/claim")
@roles_required(*BILLING)
def submit_claim(iid):
    """Marks the claim as submitted after a passing pre-check.

    Integration point: build the DHA eClaimLink (or DOH Shafafiya) XML here and
    post it via the facility's credentials.
    """
    inv, patient, insurer = _claim_context(iid)
    check = precheck_claim(inv, patient, insurer, inv["items"])
    if not check["ready"]:
        raise ApiError("Claim failed pre-check", 422, check)
    if inv["claim_status"] not in ("not_submitted", "rejected"):
        raise ApiError(f"Claim already {inv['claim_status']}", 409)
    db.update("invoices", iid, {"claim_status": "submitted"})
    audit("claim_submit", "invoice", iid)
    return jsonify(services.get_invoice(iid))


@bp.post("/invoices/<int:iid>/claim-result")
@roles_required(*BILLING)
def claim_result(iid):
    d = body()
    require(d, "result")
    if d["result"] not in ("approved", "rejected"):
        raise ApiError("result must be approved or rejected", 422)
    inv = services.get_invoice(iid)
    if inv["claim_status"] != "submitted":
        raise ApiError("Claim has not been submitted", 409)
    db.update("invoices", iid, {"claim_status": d["result"]})
    if d["result"] == "approved" and inv["insurer_due"] > 0:
        services.record_payment(iid, inv["insurer_due"], "insurance", d.get("reference", "remittance"))
    audit("claim_" + d["result"], "invoice", iid, detail=d.get("reason"))
    return jsonify(services.get_invoice(iid))

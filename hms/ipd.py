"""In-patient (IPD) money: running charges, advance deposits, interim bills, cashless pre-auth, packages.

How an Indian hospital bills an admission:
  * the patient pays an advance deposit at admission and tops it up during the stay;
  * every service, medicine and lab test is posted to the admission as it happens;
  * the billing desk can print an interim bill at any time (bed days so far + charges − deposits);
  * cashless (TPA / insurer / PM-JAY) admissions need pre-authorisation: an initial approval,
    enhancements when the bill grows, and a final approval at discharge;
  * package admissions (PM-JAY and hospital packages) are billed at the package price, which
    includes the stay and everything posted, except extra days beyond the package's days;
  * at discharge the deposits are applied to the final bill and any excess is refunded.
"""
import math
from datetime import date, datetime

from flask import current_app, g

from . import db, market, services
from .auth import ApiError
from .uae import money


def now_iso():
    """Hospital-local time (the process runs on the hospital's time zone; SQL defaults are UTC)."""
    return datetime.now().isoformat(sep=" ", timespec="seconds")


def _adm(aid):
    adm = db.query("SELECT * FROM admissions WHERE id = ?", (aid,), one=True)
    if not adm:
        raise ApiError("Admission not found", 404)
    return adm


def bed_days(adm, until=None):
    end = until or (datetime.fromisoformat(adm["discharged_at"]) if adm.get("discharged_at") else datetime.now())
    start = datetime.fromisoformat(adm["admitted_at"])
    # Billed per 24 hours, with a short grace so a discharge a few minutes past the hour isn't a whole extra day
    grace = float(current_app.config.get("BED_DAY_GRACE_HOURS", 2))
    hours = (end - start).total_seconds() / 3600
    return max(1, math.ceil(max(0.0, hours - grace) / 24))


def _ward(adm):
    return db.query("SELECT w.* FROM wards w JOIN beds b ON b.ward_id = w.id WHERE b.id = ?", (adm["bed_id"],), one=True)


def bed_line(adm, days):
    ward = _ward(adm)
    return {"item_type": "bed", "code": f"BED-{ward['ward_type'].upper()}", "description": f"{ward['name']} bed-day",
            "quantity": days, "unit_price": ward["daily_rate"],
            # India: 5% GST on non-ICU rooms above Rs 5,000/day; UAE: 0%
            "vat_rate": market.current().room_tax(ward["daily_rate"], ward["ward_type"]),
            "hsn_sac": services.SAC_HEALTH if market.current().code == "IN" else None}


def post_charge(aid, raw, source="manual"):
    """Post a service / medicine / free line to a running admission."""
    adm = _adm(aid)
    if adm["status"] != "admitted":
        raise ApiError("Admission is closed; charges can only be posted while the patient is admitted", 409)
    line = services.resolve_item(raw)
    cid = db.insert("admission_charges", {**line, "admission_id": aid, "source": source,
                                          "posted_by": (g.get("user") or {}).get("username"),
                                          "posted_at": now_iso()})
    return db.query("SELECT * FROM admission_charges WHERE id = ?", (cid,), one=True)


def charges(aid):
    return db.query("SELECT * FROM admission_charges WHERE admission_id = ? ORDER BY id", (aid,))


def deposit_summary(aid):
    rows = db.query("SELECT * FROM deposits WHERE admission_id = ? ORDER BY id", (aid,))
    received = money(sum(r["amount"] for r in rows if r["kind"] == "deposit"))
    refunded = money(sum(r["amount"] for r in rows if r["kind"] == "refund"))
    applied = db.query("SELECT COALESCE(SUM(p.amount), 0) AS s FROM payments p JOIN invoices i ON i.id = p.invoice_id "
                       "WHERE i.admission_id = ? AND p.method = 'deposit'", (aid,), one=True)["s"]
    return {"entries": rows, "received": received, "refunded": refunded, "applied": money(applied),
            "available": money(received - refunded - applied)}


def add_deposit(aid, amount, method, reference=None, kind="deposit"):
    adm = _adm(aid)
    amount = money(float(amount))
    if amount <= 0:
        raise ApiError("Amount must be positive", 422)
    if kind not in ("deposit", "refund"):
        raise ApiError("kind must be deposit or refund", 422)
    allowed = [m for m in services.PAYMENT_METHODS if m not in ("insurance", "deposit")]
    if method not in allowed:
        raise ApiError("Invalid method", 422, {"allowed": allowed})
    if method in ("upi", "net_banking", "cheque", "bank_transfer") and not reference:
        raise ApiError("A reference is required (UPI UTR / transaction / cheque number)", 422)
    if kind == "deposit" and adm["status"] != "admitted":
        raise ApiError("Admission is closed", 409)
    if kind == "refund" and amount > deposit_summary(aid)["available"] + 0.001:
        raise ApiError("Refund exceeds the unused deposit", 422)
    did = db.insert("deposits", {"admission_id": aid, "kind": kind, "amount": amount, "method": method,
                                 "reference": reference, "received_at": now_iso()})
    return db.query("SELECT * FROM deposits WHERE id = ?", (did,), one=True)


# ------------------------------------------------------------------ pre-auth (cashless)
def preauths(aid):
    return db.query("SELECT * FROM preauths WHERE admission_id = ? ORDER BY id", (aid,))


def request_preauth(aid, stage, requested_amount, diagnosis=None, icd10_codes=None):
    adm = _adm(aid)
    if not adm.get("insurer_id"):
        raise ApiError("This admission has no insurer / TPA; set payer and insurer first", 409)
    if stage not in ("initial", "enhancement", "final"):
        raise ApiError("stage must be initial, enhancement or final", 422)
    existing = preauths(aid)
    approved_initial = any(p["stage"] == "initial" and p["status"] in ("approved", "partially_approved") for p in existing)
    if stage == "initial" and any(p["stage"] == "initial" and p["status"] != "rejected" for p in existing):
        raise ApiError("An initial pre-authorisation already exists; request an enhancement instead", 409)
    if stage in ("enhancement", "final") and not approved_initial:
        raise ApiError("The initial pre-authorisation must be approved first", 409)
    if any(p["status"] in ("pending", "query") for p in existing):
        raise ApiError("A pre-authorisation request is still pending with the insurer", 409)
    amount = money(float(requested_amount))
    if amount <= 0:
        raise ApiError("requested_amount must be positive", 422)
    pid = db.insert("preauths", {
        "admission_id": aid, "insurer_id": adm["insurer_id"], "stage": stage, "requested_amount": amount,
        "diagnosis": diagnosis, "icd10_codes": ",".join(icd10_codes) if isinstance(icd10_codes, list) else icd10_codes,
        "requested_at": now_iso()})
    return db.query("SELECT * FROM preauths WHERE id = ?", (pid,), one=True)


def decide_preauth(pid, status, approved_amount=None, reference=None, remarks=None):
    pa = db.query("SELECT * FROM preauths WHERE id = ?", (pid,), one=True)
    if not pa:
        raise ApiError("Pre-authorisation not found", 404)
    if status not in ("approved", "partially_approved", "query", "rejected"):
        raise ApiError("status must be approved, partially_approved, query or rejected", 422)
    if status in ("approved", "partially_approved"):
        if approved_amount is None:
            approved_amount = pa["requested_amount"] if status == "approved" else None
        if approved_amount is None or float(approved_amount) < 0:
            raise ApiError("approved_amount is required", 422)
        if float(approved_amount) > pa["requested_amount"] + 0.001:
            raise ApiError("approved_amount cannot exceed the requested amount", 422)
        if status == "approved" and float(approved_amount) < pa["requested_amount"] - 0.001:
            status = "partially_approved"
    db.update("preauths", pid, {"status": status, "reference": reference, "remarks": remarks,
                                "approved_amount": money(float(approved_amount)) if approved_amount is not None else None,
                                "decided_at": datetime.now().isoformat(timespec="minutes")})
    # Keep any open discharge invoice's insurer share inside the approval
    for inv in db.query("SELECT id FROM invoices WHERE admission_id = ? AND status NOT IN ('void','paid')",
                        (pa["admission_id"],)):
        services.recalc_invoice(inv["id"])
    return db.query("SELECT * FROM preauths WHERE id = ?", (pid,), one=True)


# ------------------------------------------------------------------ bill
def bill_lines(aid, until=None):
    """All lines of an admission's bill as it stands: (lines, notes)."""
    adm = _adm(aid)
    days = bed_days(adm, until)
    posted = charges(aid)
    notes = []
    pkg = db.query("SELECT * FROM packages WHERE id = ?", (adm["package_id"],), one=True) if adm.get("package_id") else None
    if pkg:
        lines = [{"item_type": "package", "code": pkg["code"], "description": f"Package: {pkg['name']}",
                  "quantity": 1, "unit_price": pkg["price"], "vat_rate": 0.0,
                  "hsn_sac": services.SAC_HEALTH if market.current().code == "IN" else None}]
        extra = days - (pkg["includes_days"] or 0)
        if extra > 0:
            ln = bed_line(adm, extra)
            ln["description"] += f" (beyond {pkg['includes_days']} package days)"
            lines.append(ln)
        if posted:
            notes.append(f"{len(posted)} posted charge(s) are included in the package and not billed separately")
        return lines, notes, days, pkg
    lines = [bed_line(adm, days)]
    for c in posted:
        lines.append({k: c[k] for k in ("item_type", "code", "description", "quantity", "unit_price", "vat_rate",
                                         "line_total", "hsn_sac", "batch_no", "mrp")})
    return lines, notes, days, None


def _copay(insurer_id):
    if not insurer_id:
        return None
    ins = db.query("SELECT * FROM insurers WHERE id = ?", (insurer_id,), one=True)
    return ins


def interim_bill(aid):
    adm = _adm(aid)
    lines, notes, days, pkg = bill_lines(aid)
    built = [services.build_line(l) for l in lines]
    subtotal = money(sum(l["line_total"] for l in built))
    tax = money(sum(l["line_total"] * l["vat_rate"] for l in built))
    total = money(subtotal + tax)
    ins = _copay(adm.get("insurer_id"))
    cap = services.approved_cap(aid)
    insurer_est = 0.0
    alerts = []
    if ins:
        insurer_est = money(total * (1 - (ins["default_copay_pct"] or 0) / 100.0))
        if cap is None:
            if total > (ins["requires_preauth_over"] or 0):
                alerts.append({"level": "warning", "code": "preauth_missing",
                               "message": "Cashless admission without an approved pre-authorisation"})
            insurer_est = 0.0  # nothing is approved yet: the patient is liable until approval
        else:
            if insurer_est > cap + 0.001:
                alerts.append({"level": "warning", "code": "exceeds_approval",
                               "message": f"Bill exceeds the approved amount by {insurer_est - cap:.2f}; "
                                          "request an enhancement",
                               "shortfall": money(insurer_est - cap)})
            insurer_est = money(min(insurer_est, cap))
    patient_est = money(total - insurer_est)
    dep = deposit_summary(aid)
    balance = money(patient_est - dep["available"])
    if balance > 0 and not ins and adm["status"] == "admitted":
        alerts.append({"level": "info", "code": "collect_deposit",
                       "message": f"Deposit is short of the running bill by {balance:.2f}", "amount": balance})
    mk = market.current()
    return {
        "admission_id": aid, "status": adm["status"], "as_of": datetime.now().isoformat(timespec="minutes"),
        "bed_days": days, "package": pkg, "payer": adm.get("payer"), "insurer": ins,
        "lines": built, "notes": notes, "subtotal": subtotal, "tax": tax, "total": total,
        "tax_breakdown": mk.tax_breakdown(tax),
        "approved_amount": cap, "insurer_estimate": insurer_est, "patient_estimate": patient_est,
        "deposits": dep, "balance": balance, "refund_due": money(max(0.0, -balance)), "alerts": alerts,
        "currency": mk.currency, "preauths": preauths(aid),
        "upi_link": services.upi_link(balance, f"ADM-{aid} deposit") if balance > 0 else None,
    }


def final_invoice(aid, icd10_codes=None, extra_items=None):
    """Create the discharge invoice and apply unused deposits to the patient's share."""
    adm = _adm(aid)
    lines, _notes, _days, _pkg = bill_lines(aid)
    insurer_id = adm.get("insurer_id")
    use_patient_insurance = adm.get("payer") not in ("self",) and not insurer_id
    inv = services.create_invoice(adm["patient_id"], items=extra_items or [], lines=lines, admission_id=aid,
                                  icd10_codes=icd10_codes, insurer_id=insurer_id,
                                  use_patient_insurance=use_patient_insurance)
    available = deposit_summary(aid)["available"]
    use = money(min(available, inv["patient_due"]))
    if use > 0:
        inv = services.record_payment(inv["id"], use, "deposit", reference=f"ADM-{aid} advance")
    refund = deposit_summary(aid)["available"]
    inv["deposit_applied"] = use
    inv["refund_due"] = refund
    return inv


def mlc_register(start=None, end=None):
    start = start or date.today().replace(day=1).isoformat()
    end = end or "9999"
    adm = db.query("SELECT 'IPD' AS kind, a.id, a.mlc_number, a.police_station, a.admitted_at AS at, a.reason, "
                   "p.mrn, p.first_name || ' ' || p.last_name AS patient_name FROM admissions a "
                   "JOIN patients p ON p.id = a.patient_id WHERE a.is_mlc = 1 AND a.admitted_at >= ? AND a.admitted_at <= ? "
                   "ORDER BY a.admitted_at", (start, end))
    enc = db.query("SELECT 'OPD/ER' AS kind, e.id, e.mlc_number, NULL AS police_station, e.created_at AS at, "
                   "e.chief_complaint AS reason, p.mrn, p.first_name || ' ' || p.last_name AS patient_name "
                   "FROM encounters e JOIN patients p ON p.id = e.patient_id WHERE e.is_mlc = 1 "
                   "AND e.created_at >= ? AND e.created_at <= ? ORDER BY e.created_at", (start, end))
    return sorted(adm + enc, key=lambda r: r["at"] or "")


def next_mlc_number():
    n = db.query("SELECT (SELECT COUNT(*) FROM admissions WHERE is_mlc = 1) + "
                 "(SELECT COUNT(*) FROM encounters WHERE is_mlc = 1) AS n", one=True)["n"] + 1
    return f"MLC-{datetime.now():%Y}-{n:05d}"

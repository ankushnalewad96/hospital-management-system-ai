"""Printable documents: bill (GST/VAT), interim bill, prescription (1-0-1 in Hindi/Marathi/Arabic),
discharge summary, lab report, OPD token slip (80 mm thermal).

Printing opens a new browser tab, which cannot carry the API's bearer token. So the console first
asks for a one-time print ticket (valid 60 seconds, single use, tied to that document), then opens
/print/<kind>/<id>?t=<ticket>. Tickets are stored hashed, like login tokens.
"""
from datetime import date, datetime, timedelta, timezone

from flask import Blueprint, abort, current_app, g, jsonify, render_template, request

from .. import db, ipd, market, services
from ..auth import CLINICAL, ApiError, audit, roles_required
from ..security import hash_token, new_token
from ..utils import body, get_or_404, require

bp = Blueprint("printing", __name__)

KINDS = {
    "bill": ("billing", "receptionist", "pharmacist"),
    "interim": ("billing", "receptionist", *CLINICAL),
    "prescription": ("doctor", "nurse", "pharmacist"),
    "discharge": ("doctor", "nurse", "billing"),
    "lab": ("lab", "doctor", "nurse", "receptionist"),
    "token": ("receptionist", "nurse"),
}
TABLES = {"bill": "invoices", "interim": "admissions", "prescription": "prescriptions", "discharge": "admissions",
          "lab": "lab_orders", "token": "opd_tokens"}

# ------------------------------------------------------------------ amount in words
_ONES = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve",
         "Thirteen", "Fourteen", "Fifteen", "Sixteen", "Seventeen", "Eighteen", "Nineteen"]
_TENS = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]


def _two(n):
    return _ONES[n] if n < 20 else (_TENS[n // 10] + (" " + _ONES[n % 10] if n % 10 else ""))


def _three(n):
    h, r = divmod(n, 100)
    return " ".join(x for x in ((_ONES[h] + " Hundred") if h else "", _two(r) if r else "") if x)


def words_indian(n):
    """Indian numbering: 1,23,45,678 -> One Crore Twenty Three Lakh Forty Five Thousand Six Hundred Seventy Eight."""
    if n == 0:
        return "Zero"
    parts = []
    crore, n = divmod(n, 10_000_000)
    lakh, n = divmod(n, 100_000)
    thousand, n = divmod(n, 1000)
    if crore:
        parts.append(words_indian(crore) + " Crore")
    if lakh:
        parts.append(_two(lakh) + " Lakh")
    if thousand:
        parts.append(_two(thousand) + " Thousand")
    if n:
        parts.append(_three(n))
    return " ".join(parts)


def words_international(n):
    if n == 0:
        return "Zero"
    parts = []
    for div, name in ((1_000_000_000, "Billion"), (1_000_000, "Million"), (1000, "Thousand")):
        q, n = divmod(n, div)
        if q:
            parts.append(words_international(q) + " " + name)
    if n:
        parts.append(_three(n))
    return " ".join(parts)


def amount_in_words(amount, currency):
    amount = round(float(amount) + 1e-9, 2)
    whole, frac = int(amount), int(round((amount - int(amount)) * 100))
    if currency == "INR":
        out = "Rupees " + words_indian(whole)
        if frac:
            out += " and " + _two(frac) + " Paise"
    else:
        out = words_international(whole) + " Dirhams"
        if frac:
            out += " and " + _two(frac) + " Fils"
    return out + " Only"


# ------------------------------------------------------------------ dose instructions
SLOTS = {
    "en": ("Morning", "Afternoon", "Night", "Bedtime"),
    "hi": ("सुबह", "दोपहर", "रात", "सोते समय"),
    "mr": ("सकाळी", "दुपारी", "रात्री", "झोपताना"),
    "ar": ("صباحاً", "ظهراً", "مساءً", "قبل النوم"),
}
FOOD = {
    "en": {"before": "before food", "after": "after food", "with": "with food", "empty_stomach": "on an empty stomach",
           "bedtime": "at bedtime", "any": ""},
    "hi": {"before": "खाने से पहले", "after": "खाने के बाद", "with": "खाने के साथ", "empty_stomach": "खाली पेट",
           "bedtime": "सोते समय", "any": ""},
    "mr": {"before": "जेवणापूर्वी", "after": "जेवणानंतर", "with": "जेवणासोबत", "empty_stomach": "उपाशीपोटी",
           "bedtime": "झोपताना", "any": ""},
    "ar": {"before": "قبل الأكل", "after": "بعد الأكل", "with": "مع الأكل", "empty_stomach": "على معدة فارغة",
           "bedtime": "قبل النوم", "any": ""},
}
DAYS = {"en": "{n} days", "hi": "{n} दिन", "mr": "{n} दिवस", "ar": "{n} أيام"}
UNIT = {"en": "tablet", "hi": "गोली", "mr": "गोळी", "ar": "قرص"}


def dose_text(item, lang):
    """'1-0-1, after food, 5 days' -> 'सुबह 1 गोली, रात 1 गोली — खाने के बाद — 5 दिन'."""
    from .pharmacy import parse_pattern
    lang = lang if lang in SLOTS else "en"
    parts = []
    slots = parse_pattern(item.get("dose_pattern"))
    if slots:
        for name, q in zip(SLOTS[lang], slots):
            if q:
                parts.append(f"{name} {'½' if q == 0.5 else f'{q:g}'} {UNIT[lang] if lang != 'en' else ''}".strip())
    elif item.get("frequency"):
        parts.append(item["frequency"])
    out = ", ".join(parts)
    food = FOOD[lang].get(item.get("food_timing") or "")
    if food:
        out += f" — {food}"
    if item.get("duration_days"):
        out += " — " + DAYS[lang].format(n=item["duration_days"])
    return out


def _second_language(patient):
    mk = market.current()
    pref = (patient or {}).get("preferred_language")
    if mk.code == "IN":
        return "mr" if pref == "mr" else "hi"
    return "ar"


# ------------------------------------------------------------------ tickets
def _utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


@bp.post("/api/print-ticket")
@roles_required()
def create_ticket():
    d = body()
    require(d, "kind", "id")
    kind = d["kind"]
    if kind not in KINDS:
        raise ApiError("Unknown document kind", 422, {"kinds": list(KINDS)})
    if g.user["role"] != "admin" and g.user["role"] not in KINDS[kind]:
        raise ApiError("You do not have permission to print this document", 403)
    get_or_404(TABLES[kind], int(d["id"]), "Document")
    t = new_token()
    db.execute("DELETE FROM print_tickets WHERE expires_at < ?", (_utcnow().isoformat(timespec="seconds"),))
    db.insert("print_tickets", {"ticket_hash": hash_token(t), "kind": kind, "object_id": int(d["id"]),
                                "user_id": g.user["id"],
                                "expires_at": (_utcnow() + timedelta(seconds=60)).isoformat(timespec="seconds")},
              returning_id=False)
    return jsonify({"url": f"/print/{kind}/{int(d['id'])}?t={t}", "expires_in": 60}), 201


def _redeem(kind, oid):
    t = request.args.get("t", "")
    row = db.query("SELECT * FROM print_tickets WHERE ticket_hash = ?", (hash_token(t),), one=True) if t else None
    if not row or row["kind"] != kind or row["object_id"] != oid or \
            row["expires_at"] < _utcnow().isoformat(timespec="seconds"):
        abort(403)
    db.execute("DELETE FROM print_tickets WHERE ticket_hash = ?", (row["ticket_hash"],))
    user = db.query("SELECT id, username, full_name, role FROM users WHERE id = ?", (row["user_id"],), one=True)
    audit("print", kind, oid, user=user)
    return user


def _header(pharmacy=False):
    c = current_app.config
    mk = market.current()
    reg = {mk.tax_id_label: c.get("GSTIN" if mk.code == "IN" else "TRN")}
    return {"facility": c["FACILITY_NAME"], "address": c.get("FACILITY_ADDRESS"), "phone": c.get("FACILITY_PHONE"),
            "regulator": c.get("REGULATOR"), "tax_registration": reg,
            "drug_licence": c.get("PHARMACY_DRUG_LICENSE") if pharmacy else None, "market": mk.code,
            "currency": mk.currency, "tax_name": mk.tax_name, "printed_at": datetime.now().strftime("%d-%m-%Y %I:%M %p")}


def _patient(pid):
    p = get_or_404("patients", pid, "Patient")
    p["age"] = services.age_of(p.get("dob"))
    return p


def _fmt_dt(v):
    if not v:
        return ""
    try:
        return datetime.fromisoformat(str(v).replace("T", " ")).strftime("%d-%m-%Y %I:%M %p")
    except ValueError:
        return str(v)


@bp.app_template_filter("dt")
def _dt_filter(v):
    return _fmt_dt(v)


@bp.app_template_filter("utc_dt")
def _utc_dt_filter(v):
    """Columns filled by the SQL default (created_at, paid_at) are UTC; show them in hospital time."""
    if not v:
        return ""
    try:
        d = datetime.fromisoformat(str(v).replace("T", " ")).replace(tzinfo=timezone.utc).astimezone()
        return d.strftime("%d-%m-%Y %I:%M %p")
    except ValueError:
        return str(v)


@bp.app_template_filter("money2")
def _money_filter(v):
    v = float(v or 0)
    if market.current().code == "IN":  # 12,34,567.00
        s = f"{abs(v):.2f}"
        whole, frac = s.split(".")
        if len(whole) > 3:
            head, tail = whole[:-3], whole[-3:]
            groups = []
            while len(head) > 2:
                groups.insert(0, head[-2:])
                head = head[:-2]
            if head:
                groups.insert(0, head)
            whole = ",".join(groups + [tail])
        return ("-" if v < 0 else "") + whole + "." + frac
    return f"{v:,.2f}"


def _tax_rows(lines):
    """GST summary by rate: taxable value, CGST, SGST (India) or VAT (UAE)."""
    mk = market.current()
    by = {}
    for ln in lines:
        rate = round(float(ln["vat_rate"] or 0), 4)
        r = by.setdefault(rate, {"rate": rate, "taxable": 0.0, "tax": 0.0})
        r["taxable"] += ln["line_total"]
        r["tax"] += ln["line_total"] * rate
    rows = []
    for rate in sorted(by):
        r = by[rate]
        r["taxable"], r["tax"] = round(r["taxable"], 2), round(r["tax"], 2)
        r.update(mk.tax_breakdown(r["tax"]))
        rows.append(r)
    return rows


# ------------------------------------------------------------------ documents
@bp.get("/print/<kind>/<int:oid>")
def print_doc(kind, oid):
    if kind not in KINDS:
        abort(404)
    user = _redeem(kind, oid)
    return globals()[f"_print_{kind}"](oid, user)


def _print_bill(oid, user):
    inv = services.get_invoice(oid)
    for ln in inv["items"]:
        ln["tax"] = round(ln["line_total"] * ln["vat_rate"], 2)
    pharmacy = any(i["item_type"] == "medicine" for i in inv["items"])
    return render_template("print/bill.html", h=_header(pharmacy), inv=inv, p=_patient(inv["patient_id"]),
                           tax_rows=_tax_rows(inv["items"]), words=amount_in_words(inv["total"], inv["currency"]),
                           due_words=amount_in_words(inv["patient_due"], inv["currency"]) if inv["patient_due"] else None,
                           upi_vpa=current_app.config.get("UPI_VPA"), user=user, title="Tax Invoice"
                           if market.current().code == "IN" else "Tax Invoice / فاتورة ضريبية")


def _print_interim(oid, user):
    ib = ipd.interim_bill(oid)
    adm = get_or_404("admissions", oid)
    for ln in ib["lines"]:
        ln["tax"] = round(ln["line_total"] * ln["vat_rate"], 2)
    return render_template("print/interim.html", h=_header(), ib=ib, adm=adm, p=_patient(adm["patient_id"]),
                           tax_rows=_tax_rows(ib["lines"]), words=amount_in_words(ib["total"], ib["currency"]),
                           ward=ipd._ward(adm), user=user)


def _print_prescription(oid, user):
    from .pharmacy import _get_rx
    rx = _get_rx(oid)
    p = _patient(rx["patient_id"])
    doctor = db.query("SELECT s.*, d.name_en AS department FROM staff s LEFT JOIN departments d ON d.id = s.department_id "
                      "WHERE s.id = ?", (rx["doctor_id"],), one=True) or {}
    lang2 = _second_language(p)
    for it in rx["items"]:
        it["text_en"] = dose_text(it, "en")
        it["text_2"] = dose_text(it, lang2)
    enc = db.query("SELECT * FROM encounters WHERE id = ?", (rx["encounter_id"],), one=True) if rx.get("encounter_id") else None
    return render_template("print/prescription.html", h=_header(), rx=rx, p=p, doctor=doctor, enc=enc, lang2=lang2,
                           user=user)


def _print_discharge(oid, user):
    adm = get_or_404("admissions", oid)
    p = _patient(adm["patient_id"])
    doctor = db.query("SELECT * FROM staff WHERE id = ?", (adm["attending_doctor_id"],), one=True) \
        if adm.get("attending_doctor_id") else None
    inv = db.query("SELECT * FROM invoices WHERE admission_id = ? AND status != 'void' ORDER BY id DESC LIMIT 1",
                   (oid,), one=True)
    labs = db.query("SELECT o.id FROM lab_orders o WHERE o.admission_id = ? AND o.status = 'verified' ORDER BY o.id", (oid,))
    from .lab import get_order
    lab_orders = [get_order(r["id"]) for r in labs]
    since = adm["admitted_at"][:10]
    rx = db.query("SELECT id FROM prescriptions WHERE patient_id = ? AND created_at >= ? AND status != 'cancelled' "
                  "ORDER BY id DESC LIMIT 1", (adm["patient_id"], since), one=True)
    meds = []
    if rx:
        from .pharmacy import _get_rx
        lang2 = _second_language(p)
        for it in _get_rx(rx["id"])["items"]:
            it["text_en"], it["text_2"] = dose_text(it, "en"), dose_text(it, lang2)
            meds.append(it)
    return render_template("print/discharge.html", h=_header(), adm=adm, p=p, doctor=doctor, ward=ipd._ward(adm),
                           inv=inv, lab_orders=lab_orders, meds=meds, days=ipd.bed_days(adm), user=user)


def _print_lab(oid, user):
    from .lab import get_order
    o = get_order(oid)
    if o["status"] != "verified":
        return render_template("print/message.html", h=_header(),
                               message="This report has not been verified yet and cannot be printed."), 409
    return render_template("print/lab.html", h=_header(), o=o, p=_patient(o["patient_id"]), user=user)


def _print_token(oid, user):
    from .queue import get_token
    tok = get_token(oid)
    return render_template("print/token.html", h=_header(), t=tok, today=date.today().strftime("%d-%m-%Y"))

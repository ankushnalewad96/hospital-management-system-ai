"""Indian hospital workflow: UPI, deposits & interim bills, cashless pre-auth, packages, OPD tokens,
pharmacy batches/FEFO/MRP/Schedule H1, lab, printing, MLC, Marathi, SMS."""
import json
from datetime import date, timedelta

import pytest

from hms import create_app, db
from hms.api.printing import amount_in_words, dose_text
from hms.ai.receptionist import hindi_or_marathi
from hms.ai.triage import triage
from hms.auth import limiter
from hms.config import TestConfig

from .conftest import PG_URL, _fresh_pg_schema

RAMESH, SUNITA, ARJUN, FATIMA, AARAV = 1, 2, 3, 4, 5


@pytest.fixture
def app():
    limiter.reset()
    extra = {"MARKET": "IN", "UPI_VPA": "sanjeevani@okbank"}
    if PG_URL:
        try:
            import psycopg  # noqa: F401
            connect = None
        except ImportError:
            from tests.pg_shim import connect
        _fresh_pg_schema(PG_URL, connect or (lambda u: __import__("psycopg").connect(u)))
        return create_app(TestConfig, DATABASE_URL=PG_URL, PG_CONNECT=connect, **extra)
    return create_app(TestConfig, **extra)


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def h(client):
    cache = {}

    def _h(user):
        if user not in cache:
            pw = "Admin@12345" if user == "admin" else "Demo@12345"
            r = client.post("/api/auth/login", json={"username": user, "password": pw})
            assert r.status_code == 200, r.json
            cache[user] = {"Authorization": "Bearer " + r.json["token"]}
        return cache[user]
    return _h


def _admit(client, h, patient, **kw):
    r = client.post("/api/admissions", headers=h("dr.sharma"), json={"patient_id": patient, **kw})
    assert r.status_code == 201, r.json
    return r.json


# ------------------------------------------------------------------ money
def test_upi_payment_needs_utr_and_shows_link(client, h):
    inv = client.post("/api/billing/invoices", headers=h("billing"),
                      json={"patient_id": FATIMA, "items": [{"service_code": "OPD-NEW"}]}).json
    assert inv["upi_link"].startswith("upi://pay?pa=sanjeevani%40okbank") and "am=700.00" in inv["upi_link"]
    url = f"/api/billing/invoices/{inv['id']}/payments"
    assert client.post(url, headers=h("billing"), json={"amount": 700, "method": "upi"}).status_code == 422
    assert client.post(url, headers=h("billing"), json={"amount": 700, "method": "paytm"}).status_code == 422
    paid = client.post(url, headers=h("billing"), json={"amount": 700, "method": "upi", "reference": "UTR998877"}).json
    assert paid["status"] == "paid" and paid["upi_link"] is None


def test_deposit_interim_bill_and_discharge_refund(client, h):
    adm = _admit(client, h, AARAV, ward_type="general", payer="self")
    aid = adm["id"]
    assert adm["payer"] == "self" and adm["insurer_id"] is None
    dep = f"/api/admissions/{aid}/deposits"
    assert client.post(dep, headers=h("reception"), json={"amount": 5000, "method": "upi"}).status_code == 422
    assert client.post(dep, headers=h("dr.sharma"), json={"amount": 5000, "method": "cash"}).status_code == 403
    r = client.post(dep, headers=h("reception"), json={"amount": 5000, "method": "upi", "reference": "UTR1"})
    assert r.status_code == 201 and r.json["summary"]["available"] == 5000
    client.post(f"/api/admissions/{aid}/charges", headers=h("nurse.anjali"), json={"service_code": "IP-VISIT", "quantity": 2})
    client.post(f"/api/admissions/{aid}/charges", headers=h("nurse.anjali"), json={"medicine_id": 1, "quantity": 10})
    ib = client.get(f"/api/admissions/{aid}/interim-bill", headers=h("billing")).json
    # 1 day general bed 1500 (exempt) + 2 visits 1600 + paracetamol 10 x MRP 2 (incl. GST)
    assert ib["bed_days"] == 1 and ib["total"] == 3120.0 and ib["balance"] == -1880.0 and ib["refund_due"] == 1880.0
    assert [l["code"] for l in ib["lines"]] == ["BED-GENERAL", "IP-VISIT", "IN-0001"]
    d = client.post(f"/api/admissions/{aid}/discharge", headers=h("dr.sharma"), json={"icd10_codes": ["A90"]}).json
    inv = d["invoice"]
    assert inv["total"] == 3120.0 and inv["status"] == "paid" and inv["deposit_applied"] == 3120.0
    assert inv["refund_due"] == 1880.0 and inv["insurer_share"] == 0
    assert client.post(dep, headers=h("billing"), json={"amount": 2000, "method": "cash", "kind": "refund"}).status_code == 422
    s = client.post(dep, headers=h("billing"), json={"amount": 1880, "method": "cash", "kind": "refund"}).json["summary"]
    assert s["available"] == 0 and s["applied"] == 3120.0
    assert client.post(f"/api/admissions/{aid}/charges", headers=h("nurse.anjali"),
                       json={"service_code": "IP-VISIT"}).status_code == 409


def test_cashless_preauth_caps_insurer_share(client, h):
    adm = _admit(client, h, ARJUN, ward_type="general")
    aid = adm["id"]
    assert adm["payer"] == "insurance" and adm["insurer_id"]
    pa_url = f"/api/admissions/{aid}/preauths"
    assert client.post(pa_url, headers=h("billing"), json={"stage": "enhancement", "requested_amount": 9000}).status_code == 409
    pa = client.post(pa_url, headers=h("billing"), json={"stage": "initial", "requested_amount": 5000,
                                                          "icd10_codes": ["K35.8"]}).json
    assert pa["status"] == "pending"
    assert client.post(pa_url, headers=h("billing"), json={"stage": "enhancement", "requested_amount": 1}).status_code == 409
    assert client.get("/api/preauths", headers=h("billing")).json[0]["id"] == pa["id"]
    dec = client.post(f"/api/preauths/{pa['id']}/decision", headers=h("billing"),
                      json={"status": "approved", "approved_amount": 2000, "reference": "TPA-778"}).json
    assert dec["status"] == "partially_approved" and dec["approved_amount"] == 2000
    for _ in range(3):
        client.post(f"/api/admissions/{aid}/charges", headers=h("dr.sharma"), json={"service_code": "IP-VISIT"})
    ib = client.get(f"/api/admissions/{aid}/interim-bill", headers=h("billing")).json
    assert ib["total"] == 3900.0 and ib["approved_amount"] == 2000 and ib["insurer_estimate"] == 2000
    assert ib["patient_estimate"] == 1900.0 and any(a["code"] == "exceeds_approval" for a in ib["alerts"])
    enh = client.post(pa_url, headers=h("billing"), json={"stage": "enhancement", "requested_amount": 2000}).json
    client.post(f"/api/preauths/{enh['id']}/decision", headers=h("billing"), json={"status": "approved"})
    inv = client.post(f"/api/admissions/{aid}/discharge", headers=h("dr.sharma"), json={}).json["invoice"]
    # TPA co-pay 10%: insurer would pay 3510, approved 4000 -> 3510
    assert inv["insurer_share"] == 3510.0 and inv["patient_share"] == 390.0
    assert client.post(f"/api/preauths/{enh['id']}/decision", headers=h("billing"),
                       json={"status": "approved", "approved_amount": 99999}).status_code == 422


def test_pmjay_package_admission(client, h):
    adm = db_query(client, "SELECT * FROM admissions WHERE patient_id = ? AND status = 'admitted'", (SUNITA,))[0]
    ib = client.get(f"/api/admissions/{adm['id']}/interim-bill", headers=h("billing")).json
    assert ib["package"]["code"] == "PMJ-SG-APPX" and [l["item_type"] for l in ib["lines"]] == ["package"]
    assert ib["total"] == 22000.0 and ib["insurer_estimate"] == 22000.0 and ib["patient_estimate"] == 0
    client.post(f"/api/admissions/{adm['id']}/charges", headers=h("nurse.anjali"), json={"service_code": "OXYGEN"})
    ib = client.get(f"/api/admissions/{adm['id']}/interim-bill", headers=h("billing")).json
    assert ib["total"] == 22000.0 and "included in the package" in ib["notes"][0]
    inv = client.post(f"/api/admissions/{adm['id']}/discharge", headers=h("dr.sharma"), json={}).json["invoice"]
    assert inv["total"] == 22000.0 and inv["insurer_share"] == 22000.0 and inv["patient_due"] == 0
    pk = client.get("/api/packages?scheme=pmjay", headers=h("billing")).json
    assert {p["code"] for p in pk} >= {"PMJ-SG-APPX", "PMJ-OB-NVD"}


def db_query(client, sql, args=()):
    with client.application.app_context():
        return db.query(sql, args)


# ------------------------------------------------------------------ OPD tokens
def test_opd_tokens_priority_and_public_board(client, h):
    card = db_query(client, "SELECT id FROM departments WHERE code = 'CARD'")[0]["id"]
    rec = h("reception")
    t1 = client.post("/api/opd/tokens", headers=rec, json={"department_id": card, "patient_id": AARAV}).json
    assert t1["label"] == "CARD-001" and t1["priority"] == "normal" and t1["room"]
    assert client.post("/api/opd/tokens", headers=rec, json={"department_id": card, "patient_id": AARAV}).status_code == 409
    t2 = client.post("/api/opd/tokens", headers=rec, json={"department_id": card, "priority": "senior"}).json
    t3 = client.post("/api/opd/tokens", headers=rec, json={"department_id": card, "priority": "emergency"}).json
    assert t3["label"] == "CARD-003" and t3["ahead"] == 0 and t2["ahead"] == 0
    t1 = client.get(f"/api/opd/queue?department_id={card}", headers=rec).json
    assert [t["label"] for t in t1] == ["CARD-003", "CARD-002", "CARD-001"]
    assert t1[2]["ahead"] == 2 and t1[2]["wait_minutes"] > 0
    order = [client.post("/api/opd/call-next", headers=h("dr.sharma"), json={"department_id": card}).json["token"]["label"]
             for _ in range(3)]
    assert order == ["CARD-003", "CARD-002", "CARD-001"]
    assert client.post("/api/opd/call-next", headers=rec, json={"department_id": card}).json["token"] is None
    board = client.get("/api/public/queue?department=CARD")
    text = board.get_data(as_text=True)
    assert board.status_code == 200 and "CARD-001" in text and "Aarav" not in text and "patient" not in text
    assert client.get("/queue").status_code == 200
    sms = db_query(client, "SELECT * FROM sms_messages WHERE template = 'token'")
    assert sms and sms[0]["status"] == "logged" and "CARD-001" in sms[0]["body"]
    tid = client.get(f"/api/opd/queue?department_id={card}&status=called", headers=rec).json[0]["id"]
    assert client.post(f"/api/opd/tokens/{tid}/status", headers=rec, json={"status": "waiting"}).status_code == 200
    assert client.post(f"/api/opd/tokens/{tid}/status", headers=rec, json={"status": "done"}).status_code == 409


def test_check_in_from_appointment_issues_token(client, h):
    rec = h("reception")
    slots = client.get("/api/appointments/slots?department=IM&days=7", headers=rec).json["slots"]
    s = slots[0]
    appt = client.post("/api/appointments", headers=rec, json={"patient_id": AARAV, "doctor_id": s["doctor_id"],
                                                                "start_time": s["start_time"]}).json
    tok = client.post(f"/api/appointments/{appt['id']}/check-in", headers=rec).json
    assert tok["appointment_id"] == appt["id"] and tok["label"].startswith("IM-")
    again = client.post(f"/api/appointments/{appt['id']}/check-in", headers=rec)
    assert again.status_code == 200 and again.json["id"] == tok["id"]
    client.post(f"/api/opd/tokens/{tok['id']}/status", headers=rec, json={"status": "called"})
    client.post(f"/api/opd/tokens/{tok['id']}/status", headers=rec, json={"status": "in_consult"})
    client.post(f"/api/opd/tokens/{tok['id']}/status", headers=rec, json={"status": "done"})
    assert client.get(f"/api/appointments/{appt['id']}", headers=rec).json["status"] == "completed"


# ------------------------------------------------------------------ pharmacy
def test_batches_fefo_mrp_and_schedule_h1_register(client, h):
    ph = h("pharmacy")
    cef = db_query(client, "SELECT * FROM medicines WHERE code = 'IN-0013'")[0]
    assert cef["schedule"] == "H1" and cef["hsn_code"] == "3004"
    url = f"/api/pharmacy/medicines/{cef['id']}/batches"
    old = (date.today() - timedelta(days=1)).isoformat()
    assert client.post(url, headers=ph, json={"batch_no": "X1", "expiry_date": old, "mrp": 11, "qty": 5}).status_code == 422
    late = client.post(url, headers=ph, json={"batch_no": "late1", "expiry_date": (date.today() + timedelta(days=700)).isoformat(),
                                              "mrp": 11.5, "qty": 30, "purchase_price": 8}).json
    early = client.post(url, headers=ph, json={"batch_no": "EARLY1", "expiry_date": (date.today() + timedelta(days=90)).isoformat(),
                                               "mrp": 11, "qty": 6}).json
    assert late["batch_no"] == "LATE1"
    assert client.post(url, headers=ph, json={"batch_no": "EARLY1", "expiry_date": early["expiry_date"], "mrp": 12,
                                              "qty": 1}).status_code == 409
    rx = client.post("/api/pharmacy/prescriptions", headers=h("dr.sharma"), json={"patient_id": ARJUN, "items": [
        {"medicine_id": cef["id"], "dose_pattern": "1 - 0 - 1", "food_timing": "after", "duration_days": 5}]}).json
    item = rx["items"][0]
    assert item["dose_pattern"] == "1-0-1" and item["quantity"] == 10 and item["frequency"].startswith("twice")
    out = client.post(f"/api/pharmacy/prescriptions/{rx['id']}/dispense", headers=ph, json={}).json
    # FEFO: our 90-day batch first, then the seeded batch (expires in ~200 days), never the 700-day one
    assert [b["quantity"] for b in out["batches"]] == [6, 4] and out["batches"][0]["batch_no"] == "EARLY1"
    assert "LATE1" not in {b["batch_no"] for b in out["batches"]}
    lines = out["invoice"]["items"]
    assert all(l["hsn_sac"] == "3004" and l["mrp"] == 11.0 for l in lines)
    assert out["invoice"]["total"] == 10 * 11.0  # MRP is GST-inclusive: the patient pays the printed price
    reg = client.get("/api/pharmacy/schedule-register?schedule=H1", headers=ph).json
    reg = [r for r in reg if r["prescription_id"] == rx["id"]]
    assert len(reg) == 2 and reg[0]["patient_name"] == "Arjun Nair" and reg[0]["patient_address"] and "MMC-" in reg[0]["prescriber_name"]
    assert db_query(client, "SELECT stock_qty FROM medicines WHERE id = ?", (cef["id"],))[0]["stock_qty"] == 200 + 36 - 10
    exp = client.get("/api/pharmacy/expiry?days=60", headers=ph).json
    assert any(b["code"] == "IN-0001" for b in exp["expired"]) and any(b["code"] == "IN-0011" for b in exp["expiring"])
    # batch-tracked stock adjustments need a batch
    assert client.post(f"/api/pharmacy/medicines/{cef['id']}/stock", headers=ph,
                       json={"change": -1, "reason": "breakage"}).status_code == 422


def test_inpatient_dispense_goes_to_running_bill(client, h):
    rx = client.post("/api/pharmacy/prescriptions", headers=h("dr.sharma"), json={"patient_id": FATIMA, "items": [
        {"medicine_id": 1, "dose_pattern": "1-1-1", "duration_days": 3}]}).json
    out = client.post(f"/api/pharmacy/prescriptions/{rx['id']}/dispense", headers=h("pharmacy"), json={}).json
    assert out["invoice"] is None and out["charges_posted"] == 1 and out["admission_id"]
    charges = client.get(f"/api/admissions/{out['admission_id']}/charges", headers=h("billing")).json
    assert charges[-1]["source"] == "pharmacy" and charges[-1]["quantity"] == 9 and charges[-1]["batch_no"]


# ------------------------------------------------------------------ lab
def test_lab_order_to_verified_report(client, h):
    dr, lab = h("dr.sharma"), h("lab")
    o = client.post("/api/lab/orders", headers=dr, json={"patient_id": ARJUN, "test_codes": ["HB", "PLT", "NS1"],
                                                          "priority": "urgent"}).json
    assert o["status"] == "ordered" and o["invoice_id"] and len(o["items"]) == 3
    inv = client.get(f"/api/billing/invoices/{o['invoice_id']}", headers=h("billing")).json
    assert inv["total"] == 900.0 and all(i["hsn_sac"] == "9993" for i in inv["items"])
    res = f"/api/lab/orders/{o['id']}/results"
    assert client.post(res, headers=lab, json={"results": [{"test_id": o["items"][0]["test_id"], "value": 13}]}).status_code == 409
    assert client.post(f"/api/lab/orders/{o['id']}/collect", headers=h("nurse.anjali"), json={}).json["sample_id"]
    assert client.post(res, headers=dr, json={"results": []}).status_code == 403
    ids = {i["code"]: i["test_id"] for i in o["items"]}
    r = client.post(res, headers=lab, json={"results": [{"test_id": ids["HB"], "value": 13}, {"test_id": ids["PLT"], "value": 15}]}).json
    assert r["status"] == "collected" and r["critical"] == ["Platelet count"] and "CRITICAL" in r["alert"]
    assert client.post(f"/api/lab/orders/{o['id']}/verify", headers=lab).status_code == 409
    r = client.post(res, headers=lab, json={"results": [{"test_id": ids["NS1"], "text": "Positive"}]}).json
    assert r["status"] == "resulted"
    flags = {i["code"]: i["flag"] for i in r["items"]}
    assert flags == {"HB": "", "PLT": "LL", "NS1": None}
    v = client.post(f"/api/lab/orders/{o['id']}/verify", headers=lab).json
    assert v["status"] == "verified" and v["sms"] == "logged"
    # in-patient orders go on the running bill instead of an invoice
    ip = client.post("/api/lab/orders", headers=dr, json={"patient_id": FATIMA, "test_codes": ["CREAT"]}).json
    assert ip["invoice_id"] is None and ip["admission_id"]


# ------------------------------------------------------------------ printing
def test_amount_in_words_and_dose_text():
    assert amount_in_words(123456789.5, "INR") == ("Rupees Twelve Crore Thirty Four Lakh Fifty Six Thousand Seven Hundred "
                                                   "Eighty Nine and Fifty Paise Only")
    assert amount_in_words(6760, "INR") == "Rupees Six Thousand Seven Hundred Sixty Only"
    assert amount_in_words(1250.25, "AED") == "One Thousand Two Hundred Fifty Dirhams and Twenty Five Fils Only"
    it = {"dose_pattern": "1-0-1", "food_timing": "after", "duration_days": 5}
    assert dose_text(it, "hi") == "सुबह 1 गोली, रात 1 गोली — खाने के बाद — 5 दिन"
    assert dose_text(it, "mr") == "सकाळी 1 गोळी, रात्री 1 गोळी — जेवणानंतर — 5 दिवस"
    assert dose_text(it, "en") == "Morning 1, Night 1 — after food — 5 days"


def _print(client, headers, kind, oid):
    r = client.post("/api/print-ticket", headers=headers, json={"kind": kind, "id": oid})
    assert r.status_code == 201, r.json
    page = client.get(r.json["url"])
    return r.json["url"], page


def test_print_documents_with_one_time_tickets(client, h):
    inv = client.post("/api/billing/invoices", headers=h("billing"), json={"patient_id": FATIMA, "items": [
        {"service_code": "COS-LASER"}, {"medicine_id": 1, "quantity": 10}]}).json
    url, page = _print(client, h("billing"), "bill", inv["id"])
    html = page.get_data(as_text=True)
    assert page.status_code == 200 and "27AAAAA0000A1Z5" in html and "Drug Lic. No." in html and "CGST" in html
    assert "Rupees Three Thousand" in html and "3004" in html and "9993" in html and "sanjeevani@okbank" in html
    assert client.get(url).status_code == 403  # single use
    assert client.get(url.replace(f"/{inv['id']}?", "/999?")).status_code == 403
    assert client.post("/api/print-ticket", headers=h("pharmacy"), json={"kind": "discharge", "id": 1}).status_code == 403
    rx = client.post("/api/pharmacy/prescriptions", headers=h("dr.sharma"), json={"patient_id": RAMESH, "items": [
        {"medicine_id": 6, "dose_pattern": "1-0-0", "food_timing": "before", "duration_days": 14}]}).json
    _, page = _print(client, h("dr.sharma"), "prescription", rx["id"])
    html = page.get_data(as_text=True)
    assert "सुबह 1 गोली" in html and "खाने से पहले" in html and "MMC-" in html and "ALLERGY" in html
    adm = db_query(client, "SELECT id FROM admissions WHERE patient_id = ?", (FATIMA,))[0]["id"]
    _, page = _print(client, h("billing"), "interim", adm)
    assert "Interim Bill" in page.get_data(as_text=True)
    client.post(f"/api/admissions/{adm}/mlc", headers=h("dr.sharma"), json={"police_station": "Chatuhshrungi PS"})
    client.post(f"/api/admissions/{adm}/discharge", headers=h("dr.sharma"), json={"discharge_summary": "Platelets recovered."})
    _, page = _print(client, h("dr.sharma"), "discharge", adm)
    html = page.get_data(as_text=True)
    assert "MEDICO-LEGAL CASE" in html and "Platelets recovered." in html and "Platelet count" in html
    lab = db_query(client, "SELECT id FROM lab_orders WHERE status = 'verified'")[0]["id"]
    _, page = _print(client, h("lab"), "lab", lab)
    assert "Laboratory Report" in page.get_data(as_text=True) and "Low" in page.get_data(as_text=True)
    tok = db_query(client, "SELECT id FROM opd_tokens ORDER BY id LIMIT 1")[0]["id"]
    _, page = _print(client, h("reception"), "token", tok)
    assert "IM-001" in page.get_data(as_text=True)


# ------------------------------------------------------------------ MLC, Marathi, SMS
def test_mlc_suggestion_and_register(client, h):
    r = client.post(f"/api/patients/{ARJUN}/encounters", headers=h("dr.sharma"),
                    json={"chief_complaint": "road accident, head injury", "encounter_type": "emergency"}).json
    assert r["mlc_suggestion"]["reasons"] == ["major trauma"]
    m = client.post(f"/api/encounters/{r['id']}/mlc", headers=h("dr.sharma"), json={}).json
    assert m["is_mlc"] == 1 and m["mlc_number"].startswith("MLC-")
    assert client.post(f"/api/encounters/{r['id']}/mlc", headers=h("dr.sharma"), json={}).status_code == 409
    adm = _admit(client, h, AARAV, ward_type="general", is_mlc=True, police_station="Baner PS",
                 reason="Accidental poisoning (kerosene)")
    assert adm["is_mlc"] == 1 and adm["mlc_number"] != m["mlc_number"]
    reg = client.get("/api/mlc-register", headers=h("dr.sharma")).json
    assert {x["kind"] for x in reg} == {"IPD", "OPD/ER"}
    assert client.get("/api/mlc-register", headers=h("reception")).status_code == 403
    assert triage("zeher kha liya")["mlc_suggested"] and not triage("mild cough")["mlc_suggested"]


def test_marathi_receptionist_triage_and_sms(client, app):
    assert hindi_or_marathi("मला ताप आहे") == "mr" and hindi_or_marathi("मुझे बुखार है") == "hi"
    assert hindi_or_marathi("नमस्कार") is None
    t = triage("माझे डोके दुखत आहे", lang="mr")
    assert t["matched"] == ["headache"] and t["label"] == "कमी तातडीचे"
    r = client.post("/api/ai/receptionist", json={"message": "साप चावला आहे"}).json
    assert r["language"] == "mr" and r["intent"] == "emergency" and "108" in r["reply"]
    r = client.post("/api/ai/receptionist", json={"message": "ओपीडीची वेळ काय आहे?"}).json
    assert r["language"] == "mr" and "सोमवार ते शनिवार" in r["reply"]
    assert client.get("/chat").status_code == 200 and "मराठी" in client.get("/chat").get_data(as_text=True)


def test_sms_http_gateway_and_opt_out(client, app):
    from hms.integrations import sms
    sent = []
    app.config.update(SMS_PROVIDER="http", SMS_HTTP_URL="https://sms.example/send", SMS_API_KEY="k",
                      SMS_DLT_ENTITY_ID="1201", SMS_DLT_TEMPLATES=json.dumps({"lab_ready": "1107000000000001"}))
    app.extensions["sms_transport"] = lambda url, payload, key: (sent.append(payload) or (200, {"id": "m-1"}))
    with app.app_context():
        m = sms.send("+919765097650", "lab_ready", "mr", order="LAB-1")
        assert m["status"] == "sent" and m["provider_id"] == "m-1" and m["dlt_template_id"] == "1107000000000001"
        assert sent[0]["dlt_entity_id"] == "1201" and sent[0]["unicode"] and "तयार आहे" in sent[0]["message"]
        db.execute("UPDATE patients SET sms_opt_out = 1 WHERE id = ?", (AARAV,))
        assert sms.send("+919765097650", "lab_ready", "en", order="LAB-1")["status"] == "skipped"
        app.extensions["sms_transport"] = lambda url, payload, key: (500, {"error": "gateway down"})
        assert sms.send("+919822012345", "token", "hi", token="IM-9", department="X", room="R", wait=5)["status"] == "failed"

"""India market: ABHA, masked Aadhaar, GST, PM-JAY, Hindi/Hinglish AI receptionist."""
import hashlib
import hmac
import json

import pytest

from hms import create_app, db
from hms.ai.clinical import suggest_icd10
from hms.ai.triage import triage
from hms.auth import limiter
from hms.config import TestConfig
from hms.india import aadhaar_last4, make_aadhaar, normalize_abha_number, normalize_in_phone, room_gst_rate

from .conftest import PG_URL


@pytest.fixture
def app():
    if PG_URL:
        pytest.skip("India suite runs on SQLite")
    limiter.reset()
    return create_app(TestConfig, MARKET="IN")


@pytest.fixture
def client(app):
    return app.test_client()


def _h(client, user):
    r = client.post("/api/auth/login", json={"username": user, "password": "Admin@12345" if user == "admin" else "Demo@12345"})
    assert r.status_code == 200, r.json
    return {"Authorization": "Bearer " + r.json["token"]}


def test_india_helpers():
    assert normalize_abha_number("91 1234 5678 9012") == "91-1234-5678-9012"
    assert normalize_abha_number("1234") is None
    assert normalize_in_phone("098220 12345") == "+919822012345" and normalize_in_phone("5822012345") is None
    good = make_aadhaar("23412341234")
    assert aadhaar_last4(good) == good[-4:]
    assert aadhaar_last4(good[:-1] + str((int(good[-1]) + 1) % 10)) is None  # bad check digit
    assert room_gst_rate(6500, "private") == 0.05 and room_gst_rate(5000, "general") == 0
    assert room_gst_rate(12000, "icu") == 0  # ICU exempt whatever the rate


def test_health_and_pages(client, app):
    hj = client.get("/api/health").json
    assert hj["market"] == "IN" and hj["currency"] == "INR" and hj["facility"] == "Sanjeevani Smart Hospital"
    app.config["DEMO_MODE"] = True
    page = client.get("/").get_data(as_text=True)
    assert "dr.sharma" in page and "काल्पनिक" in page and '"currency": "INR"' in page


def test_register_with_abha_and_masked_aadhaar(client):
    h = _h(client, "reception")
    aadhaar = make_aadhaar("56781234567")
    r = client.post("/api/patients", headers=h, json={"first_name": "Kiran", "last_name": "Rao", "phone": "9123456780",
                                                       "abha_number": "91 5555 6666 7777", "aadhaar": aadhaar,
                                                       "abha_address": "Kiran.Rao@abdm", "state": "Maharashtra"})
    assert r.status_code == 201, r.json
    p = r.json
    assert p["abha_number"] == "91-5555-6666-7777" and p["phone"] == "+919123456780"
    assert p["aadhaar_last4"] == aadhaar[-4:] and p["abha_address"] == "kiran.rao@abdm"
    with client.application.app_context():  # the full Aadhaar number is stored nowhere
        row = db.query("SELECT * FROM patients WHERE id = ?", (p["id"],), one=True)
        assert aadhaar not in json.dumps(row)
    detail = client.get(f"/api/patients/{p['id']}", headers=h).json
    assert detail["aadhaar_masked"] == f"XXXX-XXXX-{aadhaar[-4:]}"
    assert client.get("/api/patients/lookup?abha_number=91555566667777", headers=h).json["id"] == p["id"]
    dup = client.post("/api/patients", headers=h, json={"first_name": "X", "last_name": "Y", "abha_number": "91-5555-6666-7777"})
    assert dup.status_code == 409
    bad = client.post("/api/patients", headers=h, json={"first_name": "X", "last_name": "Y", "phone": "9123456781",
                                                        "aadhaar": "123412341234"})
    assert bad.status_code == 422


def test_gst_invoice_rules(client):
    h = _h(client, "billing")
    inv = client.post("/api/billing/invoices", headers=h, json={"patient_id": 4, "items": [  # Fatima: self-pay
        {"service_code": "OPD-NEW"}, {"service_code": "COS-LASER"},
        {"medicine_id": 1, "quantity": 10}, {"medicine_id": 12, "quantity": 1}]}).json
    # OPD exempt; cosmetic 18% of 3000 = 540; life-saving drug 0%;
    # paracetamol sells at MRP Rs 2 incl. 5% GST: taxable 10 x 2/1.05 = 19.05, GST 0.95 (total still Rs 20 at MRP)
    assert inv["currency"] == "INR" and inv["tax_name"] == "GST"
    assert inv["subtotal"] == 6219.05 and inv["vat_amount"] == 540.95 and inv["total"] == 6760.0
    assert inv["tax_breakdown"] == {"CGST": 270.48, "SGST": 270.47}
    para = next(i for i in inv["items"] if i["code"] == "IN-0001")
    assert para["hsn_sac"] == "3004" and para["mrp"] == 2.0 and para["batch_no"]  # FEFO batch printed on the bill
    assert "GSTIN" in inv["tax_registration"] and inv["patient_share"] == 6760.0


def test_room_gst_on_discharge(client):
    n = _h(client, "nurse.anjali")
    priv = client.post("/api/admissions", headers=n, json={"patient_id": 5, "ward_type": "private", "reason": "observation"})
    assert priv.status_code == 201, priv.json
    d = client.post(f"/api/admissions/{priv.json['id']}/discharge", headers=n, json={}).json
    assert d["invoice"]["subtotal"] == 6500.0 and d["invoice"]["vat_amount"] == 325.0  # 5%: above Rs 5,000/day
    icu = client.post("/api/admissions", headers=n, json={"patient_id": 1, "ward_type": "icu", "reason": "sepsis"}).json
    d = client.post(f"/api/admissions/{icu['id']}/discharge", headers=n, json={}).json
    assert d["invoice"]["subtotal"] == 12000.0 and d["invoice"]["vat_amount"] == 0.0  # ICU exempt
    gen = client.post("/api/admissions", headers=n, json={"patient_id": 3, "ward_type": "general"}).json
    d = client.post(f"/api/admissions/{gen['id']}/discharge", headers=n, json={}).json
    assert d["invoice"]["vat_amount"] == 0.0  # Rs 1,500/day: exempt


def test_pmjay_claim_check(client):
    h = _h(client, "billing")
    inv = client.post("/api/billing/invoices", headers=h, json={"patient_id": 2, "items": [{"service_code": "OPD-NEW"}],
                                                                 "icd10_codes": ["J06.9"]}).json
    assert inv["insurer_share"] == 700.0 and inv["patient_share"] == 0  # PM-JAY: no co-pay
    check = client.get(f"/api/billing/invoices/{inv['id']}/claim-check", headers=h).json
    assert check["ready"] and any("pre-authorisation" in i["message"] for i in check["issues"])
    with client.application.app_context():
        db.execute("UPDATE patients SET pmjay_id = NULL, abha_number = NULL WHERE id = 2")
    check = client.get(f"/api/billing/invoices/{inv['id']}/claim-check", headers=h).json
    assert not check["ready"] and any(i["field"] == "pmjay_id" for i in check["issues"])


def test_who_icd10_and_fahrenheit(app):
    with app.app_context():
        codes = [c["code"] for c in suggest_icd10("low back pain and migraine")]
        assert "M54.5" in codes and "G43.9" in codes  # WHO ICD-10, not US ICD-10-CM
        r = triage("bachche ko 103 F bukhar hai")
        assert r["level"] == 3 and r["department_code"] == "PED"
        r = triage("papa ko seene mein dard ho raha hai")
        assert r["emergency"] and "108" in r["advice"]


def say(client, sid, msg):
    r = client.post("/api/ai/receptionist", json={"message": msg, "session_id": sid}).json
    return r["session_id"], r


def test_hindi_booking_flow_existing_patient(client):
    sid, r = say(client, None, "नमस्ते")
    assert r["intent"] == "greet" and r["language"] == "hi" and "Sanjeevani" in r["reply"]
    sid, r = say(client, sid, "मुझे अपॉइंटमेंट बुक करना है")
    assert r["intent"] == "book" and "आभा" in r["reply"]
    sid, r = say(client, sid, "मेरा नंबर 9876501234 है")  # Sunita Verma
    assert "Sunita" in r["reply"] and r["intent"] == "book"
    sid, r = say(client, sid, "मुझे बुखार और खांसी है")
    assert r["intent"] == "offer_slots" and r["slots"]
    sid, r = say(client, sid, "१")  # Devanagari digit one
    assert r["intent"] == "booked" and "आयुष्मान" in r["reply"]


def test_new_patient_registers_with_abha(client):
    sid, r = say(client, None, "I want to book an appointment")
    assert "ABHA" in r["reply"]
    sid, r = say(client, sid, "my ABHA is 91-2222-3333-4444")
    assert r["intent"] == "register"
    sid, r = say(client, sid, "Ravi Kumar")
    assert "MRN" in r["reply"]
    with client.application.app_context():
        p = db.query("SELECT * FROM patients WHERE abha_number = '91-2222-3333-4444'", one=True)
        assert p["first_name"] == "Ravi"


def test_emergency_uses_indian_numbers_and_gulf_patients_get_arabic(client):
    sid, r = say(client, None, "seene mein dard ho raha hai")
    assert r["intent"] == "emergency" and "108" in r["reply"] and "998" not in r["reply"]
    sid, r = say(client, None, "هل يمكنكم إرسال خطاب لتأشيرة العلاج؟")
    assert r["language"] == "ar" and r["intent"] == "faq"
    sid, r = say(client, None, "ओपीडी का समय क्या है?")
    assert r["intent"] == "faq" and "सोमवार" in r["reply"]


def test_whatsapp_recognises_indian_number(app, client):
    calls = []
    app.extensions["whatsapp_transport"] = lambda url, payload, token: (
        calls.append(payload) or (200, {"messages": [{"id": f"wamid.o{len(calls)}"}]}))
    m = {"from": "919822012345", "id": "wamid.in1", "type": "text", "text": {"body": "नमस्ते"}}
    raw = json.dumps({"entry": [{"changes": [{"value": {"contacts": [{"wa_id": "919822012345"}], "messages": [m]}}]}]}).encode()
    sig = "sha256=" + hmac.new(b"test-app-secret", raw, hashlib.sha256).hexdigest()
    r = client.post("/webhooks/whatsapp", data=raw, headers={"X-Hub-Signature-256": sig, "Content-Type": "application/json"})
    assert r.json["processed"] == ["greet"]
    buttons = calls[-1]["interactive"]["action"]["buttons"]
    assert buttons[0]["reply"]["title"] == "अपॉइंटमेंट बुक करें"
    with app.app_context():
        s = db.query("SELECT patient_id FROM chat_sessions WHERE id = 'wa:919822012345'", one=True)
        assert s["patient_id"] == 1  # Ramesh Patil recognised by his WhatsApp number

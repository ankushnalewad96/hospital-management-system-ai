from hms.uae import make_emirates_id


def _slot(client, h, dept="IM"):
    r = client.get(f"/api/appointments/slots?department={dept}&limit=5", headers=h)
    assert r.status_code == 200 and r.json["slots"], r.json
    return r.json["slots"][0]


def test_auth_and_rbac(client, login):
    assert client.get("/api/patients").status_code == 401
    assert client.post("/api/auth/login", json={"username": "admin", "password": "nope"}).status_code == 401
    pharm = login("pharmacy")
    assert client.post("/api/appointments", json={}, headers=pharm).status_code == 403
    assert client.get("/api/health").json["status"] == "ok"


def test_patient_registration_validation_and_audit(client, login, admin):
    h = login("reception")
    eid = make_emirates_id(1995, 7777777)
    r = client.post("/api/patients", headers=h, json={"first_name": "Layla", "last_name": "Nasser", "emirates_id": eid,
                                                       "phone": "055 111 2233", "dob": "1995-02-02", "gender": "F"})
    assert r.status_code == 201, r.json
    p = r.json
    assert p["phone"] == "+971551112233" and p["mrn"].startswith("MRN")
    # duplicate Emirates ID
    assert client.post("/api/patients", headers=h, json={"first_name": "X", "last_name": "Y", "emirates_id": eid}).status_code == 409
    # bad checksum
    bad = eid[:-1] + str((int(eid[-1]) + 1) % 10)
    assert client.post("/api/patients", headers=h, json={"first_name": "X", "last_name": "Y", "emirates_id": bad}).status_code == 422
    assert client.get(f"/api/patients/lookup?emirates_id={eid}", headers=h).json["id"] == p["id"]
    client.get(f"/api/patients/{p['id']}", headers=h)
    logs = client.get(f"/api/auth/audit?entity=patient&entity_id={p['id']}", headers=admin).json
    assert {"create", "read", "lookup"} <= {l["action"] for l in logs}


def test_booking_double_booking_and_status_flow(client, login):
    h = login("reception")
    s = _slot(client, h)
    r = client.post("/api/appointments", headers=h, json={"patient_id": 2, "doctor_id": s["doctor_id"],
                                                          "start_time": s["start_time"], "reason": "follow up"})
    assert r.status_code == 201, r.json
    appt = r.json
    assert 0 <= appt["no_show"]["probability"] <= 1
    # patient 2 has 2 prior no-shows in seed data -> should not be low risk
    assert appt["no_show"]["band"] in ("medium", "high")
    clash = client.post("/api/appointments", headers=h, json={"patient_id": 1, "doctor_id": s["doctor_id"],
                                                              "start_time": s["start_time"]})
    assert clash.status_code == 409 and clash.json["details"]["alternatives"]
    assert client.post(f"/api/appointments/{appt['id']}/status", headers=h, json={"status": "completed"}).status_code == 409
    assert client.post(f"/api/appointments/{appt['id']}/status", headers=h, json={"status": "checked_in"}).json["status"] == "checked_in"


def test_auto_assign_doctor_from_symptoms(client, login):
    h = login("reception")
    s = _slot(client, h, "DERM")
    r = client.post("/api/appointments", headers=h, json={"patient_id": 3, "start_time": s["start_time"],
                                                          "reason": "itchy rash on arms"})
    assert r.status_code == 201, r.json
    assert r.json["department_name"] == "Dermatology" and r.json["triage"]["department_code"] == "DERM"


def test_billing_vat_insurance_and_claims(client, login):
    h = login("billing")
    # Patient 2 has the 10% co-pay insurer
    r = client.post("/api/billing/invoices", headers=h, json={
        "patient_id": 2, "items": [{"service_code": "99203"}, {"service_code": "15780"}], "icd10_codes": ["L70.0"]})
    assert r.status_code == 201, r.json
    inv = r.json
    assert inv["subtotal"] == 1500.0
    assert inv["vat_amount"] == 60.0          # 5% only on the cosmetic line
    assert inv["total"] == 1560.0
    assert inv["insurer_share"] == 1404.0 and inv["patient_share"] == 156.0
    # Over-paying the patient share is rejected
    assert client.post(f"/api/billing/invoices/{inv['id']}/payments", headers=h,
                       json={"amount": 500, "method": "card"}).status_code == 422
    inv = client.post(f"/api/billing/invoices/{inv['id']}/payments", headers=h, json={"amount": 156, "method": "card"}).json
    assert inv["status"] == "partially_paid" and inv["patient_due"] == 0
    check = client.get(f"/api/billing/invoices/{inv['id']}/claim-check", headers=h).json
    assert check["ready"] and any(i["field"] == "prior_authorization" for i in check["issues"])
    assert client.post(f"/api/billing/invoices/{inv['id']}/claim", headers=h).json["claim_status"] == "submitted"
    inv = client.post(f"/api/billing/invoices/{inv['id']}/claim-result", headers=h, json={"result": "approved"}).json
    assert inv["status"] == "paid" and inv["balance_due"] == 0


def test_claim_blocked_without_diagnosis(client, login):
    h = login("billing")
    inv = client.post("/api/billing/invoices", headers=h, json={"patient_id": 1, "items": [{"service_code": "99213"}]}).json
    r = client.post(f"/api/billing/invoices/{inv['id']}/claim", headers=h)
    assert r.status_code == 422 and any(i["field"] == "icd10_codes" for i in r.json["details"]["issues"])


def test_prescription_safety_and_dispense(client, login):
    doc, ph = login("dr.ahmed"), login("pharmacy")
    # Patient 1 is allergic to penicillin; medicine 2 is amoxicillin
    r = client.post("/api/pharmacy/prescriptions", headers=doc, json={"patient_id": 1, "items": [{"medicine_id": 2, "quantity": 10}]})
    assert r.status_code == 409 and r.json["details"]["warnings"][0]["type"] == "allergy"
    r = client.post("/api/pharmacy/prescriptions", headers=doc, json={"patient_id": 1, "items": [{"medicine_id": 1, "quantity": 10}]})
    assert r.status_code == 201
    stock_before = client.get("/api/pharmacy/medicines?q=Panadol", headers=ph).json[0]["stock_qty"]
    d = client.post(f"/api/pharmacy/prescriptions/{r.json['id']}/dispense", headers=ph, json={}).json
    assert d["prescription"]["status"] == "dispensed" and d["invoice"]["total"] == 5.0
    assert client.get("/api/pharmacy/medicines?q=Panadol", headers=ph).json[0]["stock_qty"] == stock_before - 10
    fc = client.get("/api/pharmacy/forecast", headers=ph).json
    assert fc[0]["needs_reorder"]  # metformin is seeded below reorder level


def test_admission_bed_allocation_and_discharge(client, login):
    n = login("nurse.fatima")
    # Patient 5 is a child -> pediatric ward
    r = client.post("/api/admissions", headers=n, json={"patient_id": 5, "reason": "asthma exacerbation"})
    assert r.status_code == 201, r.json
    assert r.json["ward_type"] == "pediatric"
    assert client.post("/api/admissions", headers=n, json={"patient_id": 5}).status_code == 409
    occ = client.get("/api/beds/occupancy", headers=n).json
    assert occ["occupied"] == 1
    d = client.post(f"/api/admissions/{r.json['id']}/discharge", headers=n, json={"discharge_summary": "stable"}).json
    assert d["admission"]["status"] == "discharged" and d["invoice"]["total"] == 800.0
    bed = [b for b in client.get("/api/beds", headers=n).json if b["id"] == r.json["bed_id"]][0]
    assert bed["status"] == "cleaning"


def test_female_patient_not_put_in_male_ward(client, login):
    n = login("nurse.fatima")
    r = client.post("/api/admissions", headers=n, json={"patient_id": 4, "reason": "pneumonia"})
    bed = [b for b in client.get("/api/beds", headers=n).json if b["id"] == r.json["bed_id"]][0]
    assert bed["gender_policy"] in ("female", "mixed")


def test_receptionist_full_booking_flow_new_patient(client):
    eid = make_emirates_id(2000, 4242424)
    sid = None

    def say(msg):
        nonlocal sid
        r = client.post("/api/ai/receptionist", json={"message": msg, "session_id": sid}).json
        sid = r["session_id"]
        return r

    assert say("hello")["intent"] == "greet"
    assert say("I'd like to book an appointment")["intent"] == "book"
    assert say(f"my emirates id is {eid}")["intent"] == "register"
    r = say("Omar Farouk")
    assert "MRN" in r["reply"] and r["intent"] == "book"
    r = say("I have a toothache")
    assert r["intent"] == "offer_slots" and r["slots"]
    r = say("2")
    assert r["intent"] == "booked" and r["appointment"]["source"] == "ai_receptionist"
    r = say("show my appointments")
    assert r["intent"] == "my_appts" and len(r["appointments"]) == 1


def test_receptionist_emergency_and_faq_and_arabic(client):
    r = client.post("/api/ai/receptionist", json={"message": "my father collapsed and is not breathing"}).json
    assert r["intent"] == "emergency" and "998" in r["reply"]
    r = client.post("/api/ai/receptionist", json={"message": "Do you have parking?"}).json
    assert r["intent"] == "faq" and r["sources"]
    r = client.post("/api/ai/receptionist", json={"message": "Hi, is there parking?"}).json
    assert r["intent"] == "faq" and "parking" in r["reply"].lower()  # greeting + question answers the question
    assert client.post("/api/ai/receptionist", json={"message": "good morning, how are you?"}).json["intent"] == "greet"
    r = client.post("/api/ai/receptionist", json={"message": "هل تقبلون التأمين؟"}).json
    assert r["language"] == "ar" and r["intent"] == "faq"
    r = client.post("/api/ai/receptionist", json={"message": "can I talk to a real person"}).json
    assert r["handoff"] is True


def test_kb_document_added_is_searchable(client, admin):
    r = client.post("/api/ai/kb/documents", headers=admin, json={
        "title": "Hajj vaccination", "content": "Meningococcal ACWY vaccine for Hajj and Umrah is available at the travel clinic for AED 250."})
    assert r.status_code == 201
    ans = client.post("/api/ai/ask", json={"question": "Do you give the Hajj vaccine?"}).json
    assert "Meningococcal" in ans["answer"]


def test_dashboard(client, admin):
    d = client.get("/api/dashboard", headers=admin).json
    assert d["counts"]["doctors"] == 16
    assert d["licence_alerts"] and d["low_stock"]


def test_login_ignores_case_and_spaces(client):
    """Phones capitalise the first letter and keyboards add a trailing space."""
    r = client.post("/api/auth/login", json={"username": "  Reception ", "password": "Demo@12345"})
    assert r.status_code == 200
    assert client.post("/api/auth/login", json={"username": "RECEPTION", "password": "wrong"}).status_code == 401


def test_slots_without_symptoms_and_24h_shifts(client, login):
    auth = login
    """A round-the-clock (0-24) doctor used to crash the slot finder."""
    from hms import db
    with client.application.app_context():
        doc = db.query("SELECT id FROM staff WHERE role = 'doctor' ORDER BY id LIMIT 1", one=True)
        db.execute("UPDATE staff SET shift_start = 0, shift_end = 24, working_days = '0,1,2,3,4,5,6' WHERE id = ?", (doc["id"],))
    r = client.get("/api/appointments/slots", headers=auth("reception"))
    assert r.status_code == 200 and r.json["slots"]
    with client.application.app_context():  # overnight shift 20:00-08:00
        db.execute("UPDATE staff SET shift_start = 20, shift_end = 8 WHERE id = ?", (doc["id"],))
    r = client.get(f"/api/appointments/slots?doctor_id={doc['id']}", headers=auth("reception"))
    assert r.status_code == 200
    for s in r.json["slots"]:
        hour = int(s["start_time"][11:13])
        assert hour >= 20 or hour < 8


def test_patient_search_full_name_and_digits(client, login):
    auth = login
    rows = client.get("/api/patients?q=", headers=auth("reception")).json
    p = rows[-1]
    full = f"{p['first_name']} {p['last_name']}"
    assert any(r["id"] == p["id"] for r in client.get(f"/api/patients?q={full}", headers=auth("reception")).json)
    digits = "".join(ch for ch in p["phone"] if ch.isdigit())[-7:]
    assert any(r["id"] == p["id"] for r in client.get(f"/api/patients?q={digits}", headers=auth("reception")).json)

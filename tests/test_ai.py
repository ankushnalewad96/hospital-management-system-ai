from datetime import datetime, timedelta

from hms.ai import noshow, rag
from hms.ai.clinical import check_prescription, precheck_claim, suggest_icd10, suggest_ward_type
from hms.ai.triage import triage


def test_triage_emergency_en_and_ar():
    r = triage("Severe chest pain going to my left arm")
    assert r["emergency"] and r["level"] == 2 and r["department_code"] == "EM"
    r = triage("والدي يشعر بألم في الصدر")
    assert r["emergency"]
    assert triage("he is unconscious and not breathing")["level"] == 1


def test_triage_routing_and_modifiers():
    assert triage("I have a rash and itching")["department_code"] == "DERM"
    assert triage("toothache since yesterday")["department_code"] == "DENT"
    assert triage("cough and sore throat", age=6)["department_code"] == "PED"
    assert triage("fever 39.5 c and cough")["level"] == 3
    assert triage("nausea", pregnant=True)["department_code"] == "OBG"
    assert triage("my child has an ear infection and fever")["department_code"] == "PED"
    assert triage("ابني عنده حرارة وكحة")["department_code"] == "PED"
    # no false positive: "heartburn" must not trigger cardiology / heart attack
    r = triage("heartburn after meals")
    assert r["department_code"] == "GI" and not r["emergency"]


def test_noshow_model_orders_risk_sensibly():
    start = datetime.now() + timedelta(days=20)
    low = noshow.predict(noshow.features(start.replace(hour=11), prior_total=10, prior_no_shows=0, insured=True,
                                         reminder_confirmed=True))
    high = noshow.predict(noshow.features(start.replace(hour=8), age=25, prior_total=4, prior_no_shows=3, insured=False))
    assert low["probability"] < high["probability"]
    assert high["band"] == "high" and high["recommended_actions"]


def test_noshow_fit_runs():
    rows = [({"prior_no_show_rate": 1.0, "lead_days": 20}, 1)] * 20 + [({"prior_no_show_rate": 0.0, "lead_days": 1}, 0)] * 20
    w = noshow.fit_from_history(rows, epochs=50)
    assert w["prior_no_show_rate"] > noshow.COEFFS["prior_no_show_rate"]


def test_icd10_and_drug_checks():
    codes = [c["code"] for c in suggest_icd10("Type 2 diabetes and hypertension follow-up")]
    assert "E11.9" in codes and "I10" in codes
    w = check_prescription(["amoxicillin"], allergies="Penicillin")
    assert w and w[0]["severity"] == "contraindicated"
    w = check_prescription(["aspirin"], current_meds=["warfarin"])
    assert any(x["type"] == "interaction" and x["severity"] == "major" for x in w)
    assert check_prescription(["paracetamol"]) == []


def test_claim_precheck():
    inv = {"total": 2000, "icd10_codes": None}
    patient = {"emirates_id": None, "insurance_member_id": "M1", "insurance_expiry": "2000-01-01"}
    insurer = {"requires_preauth_over": 1000}
    r = precheck_claim(inv, patient, insurer, [{"item_type": "service", "code": None, "description": "X"}])
    fields = {i["field"] for i in r["issues"]}
    assert not r["ready"]
    assert {"emirates_id", "insurance_expiry", "icd10_codes", "items", "prior_authorization"} <= fields


def test_ward_suggestion():
    assert suggest_ward_type(age=5) == "pediatric"
    assert suggest_ward_type(triage_level=1) == "icu"
    assert suggest_ward_type(reason="planned c-section") == "maternity"
    assert suggest_ward_type(reason="suspected TB ", infectious=False) == "isolation"
    assert suggest_ward_type(age=40) == "general"


def test_rag_answers_from_knowledge(app):
    with app.app_context():
        from hms import market
        kdir = market.knowledge_dir()
        r = rag.answer("What are the visiting hours?", kdir)
        assert "10:00 AM" in r["answer"] and r["sources"][0]["source"] == "visiting_admissions"
        r = rag.answer("is there parking?", kdir)
        assert "parking" in r["answer"].lower()
        r = rag.answer("ما هي ساعات العمل", kdir)
        assert r["sources"][0]["source"] == "faq_ar"
        assert rag.answer("quantum chromodynamics lattice", kdir)["answer"] is None

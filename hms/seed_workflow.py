"""Demo data for the hospital workflow modules (lab, OPD tokens, IPD money, pharmacy batches).
Shared by both markets; India also gets drug schedules, HSN codes, MRP batches and PM-JAY-style packages.
All names, numbers and rates are fictional and for demonstration only."""
from datetime import date, datetime, timedelta

from . import db
from .auth import create_user

# code, name, category, sample, unit, ref_low, ref_high, ref_text, crit_low, crit_high, price INR, price AED, TAT h
LAB_TESTS = [
    ("HB", "Haemoglobin", "lab", "EDTA blood", "g/dL", 12, 16, "12 - 16", 7, 20, 150, 40, 4),
    ("WBC", "Total leucocyte count (WBC)", "lab", "EDTA blood", "x10^3/uL", 4, 11, "4 - 11", 2, 30, 150, 40, 4),
    ("PLT", "Platelet count", "lab", "EDTA blood", "x10^3/uL", 150, 450, "150 - 450", 20, 1000, 150, 40, 4),
    ("FBS", "Blood sugar, fasting", "lab", "Fluoride plasma", "mg/dL", 70, 100, "70 - 100", 50, 400, 80, 30, 2),
    ("HBA1C", "HbA1c", "lab", "EDTA blood", "%", 4, 5.6, "4.0 - 5.6 (diabetes >= 6.5)", None, None, 450, 90, 24),
    ("CREAT", "Serum creatinine", "lab", "Serum", "mg/dL", 0.6, 1.2, "0.6 - 1.2", None, 5, 200, 50, 6),
    ("TSH", "TSH", "lab", "Serum", "uIU/mL", 0.4, 4.0, "0.4 - 4.0", None, None, 350, 80, 24),
    ("NS1", "Dengue NS1 antigen", "lab", "Serum", None, None, None, "Negative", None, None, 600, 120, 6),
    ("MP", "Malaria parasite (smear / rapid)", "lab", "EDTA blood", None, None, None, "Not detected", None, None, 200, 60, 4),
    ("URINE", "Urine routine & microscopy", "lab", "Urine", None, None, None, "See report", None, None, 150, 40, 4),
    ("XRCH", "X-ray chest PA view", "radiology", None, None, None, None, None, None, None, 400, 150, 2),
    ("USGA", "Ultrasound abdomen & pelvis", "radiology", None, None, None, None, None, None, None, 1200, 400, 4),
    ("CTH", "CT scan head (plain)", "radiology", None, None, None, None, None, None, None, 3000, 900, 6),
]

# India: drug schedule and HSN for the seeded medicines (Drugs & Cosmetics Rules, 1945)
IN_SCHEDULES = {"IN-0002": "H", "IN-0005": "H", "IN-0007": "H", "IN-0008": "H", "IN-0011": "H", "IN-0012": "H",
                "IN-0006": "H", "IN-0009": "H"}
# extra medicines for the Schedule H1 register: code, name, generic, form, strength, MRP/unit, reorder, schedule
IN_EXTRA_MEDICINES = [
    ("IN-0013", "Cefixime 200mg", "cefixime", "tablet", "200mg", 11.0, 60, "H1"),
    ("IN-0014", "Alprazolam 0.25mg", "alprazolam", "tablet", "0.25mg", 2.5, 30, "H1"),
]
# code, name, scheme, specialty, price INR, days included
IN_PACKAGES = [
    ("PMJ-SG-APPX", "Appendicectomy (laparoscopic) - PM-JAY demo rate", "pmjay", "General Surgery", 22000, 3),
    ("PMJ-OB-NVD", "Normal delivery - PM-JAY demo rate", "pmjay", "Obstetrics", 9000, 2),
    ("PMJ-OB-LSCS", "Caesarean section - PM-JAY demo rate", "pmjay", "Obstetrics", 15000, 4),
    ("HOSP-CAT", "Cataract surgery (phaco + foldable IOL)", "hospital", "Ophthalmology", 28000, 1),
    ("HOSP-NVD", "Normal delivery package (general ward)", "hospital", "Obstetrics", 35000, 2),
    ("HOSP-CS", "Caesarean delivery package (general ward)", "hospital", "Obstetrics", 65000, 4),
    ("HOSP-HERN", "Hernia repair (open mesh) package", "hospital", "General Surgery", 55000, 2),
]


def _now(days=0, hours=0):
    return (datetime.now() - timedelta(days=days, hours=hours)).isoformat(sep=" ", timespec="seconds")


def seed_workflow(market_code, lab_staff_name, rooms=True):
    india = market_code == "IN"
    for (code, name, cat, sample, unit, lo, hi, ref, clo, chi, inr, aed, tat) in LAB_TESTS:
        db.insert("lab_tests", {"code": code, "name": name, "category": cat, "sample_type": sample, "unit": unit,
                                "ref_low": lo, "ref_high": hi, "ref_text": ref, "critical_low": clo, "critical_high": chi,
                                "price": inr if india else aed, "tat_hours": tat, "sac_code": "9993" if india else None},
                  commit=False)
    if rooms:  # consulting room per doctor, shown on the token display
        for i, d in enumerate(db.query("SELECT id FROM staff WHERE role = 'doctor' ORDER BY id"), 1):
            db.update("staff", d["id"], {"room": f"OPD Room {100 + i}"}, commit=False)
    tech = db.insert("staff", {"full_name": lab_staff_name, "role": "technician", "languages": "en,hi,mr" if india else "en,ar"},
                     commit=False)
    db.get_db().commit()
    create_user("lab", "Demo@12345", lab_staff_name, "lab", tech, enforce_policy=False)
    if india:
        _seed_india_pharmacy()
        for code, name, scheme, spec, price, days in IN_PACKAGES:
            db.insert("packages", {"code": code, "name": name, "scheme": scheme, "specialty": spec, "price": price,
                                   "includes_days": days}, commit=False)
        db.get_db().commit()
        _seed_india_live_demo()


def _seed_india_pharmacy():
    for code, name, gen, form, strength, mrp, reorder, schedule in IN_EXTRA_MEDICINES:
        db.insert("medicines", {"code": code, "name": name, "generic_name": gen, "form": form, "strength": strength,
                                "unit_price": mrp, "stock_qty": 0, "reorder_level": reorder, "tax_rate": 0.05,
                                "mohap_registered": 1}, commit=False)
    today = date.today()
    for m in db.query("SELECT * FROM medicines ORDER BY id"):
        db.update("medicines", m["id"], {"hsn_code": "3004", "schedule": IN_SCHEDULES.get(m["code"]) or
                                         next((x[7] for x in IN_EXTRA_MEDICINES if x[0] == m["code"]), "OTC")},
                  commit=False)
        total = m["stock_qty"] or 200
        # Two batches per medicine: the older one expires first (FEFO picks it), plus a near-expiry case
        older_exp = today + timedelta(days=45 if m["code"] == "IN-0011" else 200)
        batches = [(f"{m['code'][-4:]}A{today:%y}", older_exp, total // 3),
                   (f"{m['code'][-4:]}B{today:%y}", today + timedelta(days=600), total - total // 3)]
        for bno, exp, qty in batches:
            bid = db.insert("medicine_batches", {"medicine_id": m["id"], "batch_no": bno, "expiry_date": exp.isoformat(),
                                                 "mrp": m["unit_price"], "purchase_price": round(m["unit_price"] * 0.72, 2),
                                                 "qty": qty, "supplier": "Demo Pharma Distributors, Pune",
                                                 "received_at": _now(days=30)}, commit=False)
            db.insert("stock_movements", {"medicine_id": m["id"], "change": qty, "reason": f"received batch {bno}",
                                          "batch_id": bid, "ts": _now(days=30).replace(" ", "T")}, commit=False)
        db.update("medicines", m["id"], {"stock_qty": total, "expiry_date": older_exp.isoformat()}, commit=False)
    # an expired strip still on the shelf, for the expiry report
    para = db.query("SELECT * FROM medicines WHERE code = 'IN-0001'", one=True)
    db.insert("medicine_batches", {"medicine_id": para["id"], "batch_no": f"0001X{today:%y}",
                                   "expiry_date": (today - timedelta(days=10)).isoformat(), "mrp": para["unit_price"],
                                   "qty": 20, "supplier": "Demo Pharma Distributors, Pune", "received_at": _now(days=400)},
              commit=False)
    db.get_db().commit()


def _seed_india_live_demo():
    """Today's OPD queue, two in-patients (self-pay with deposit; PM-JAY package) and a verified lab report."""
    pats = {p["first_name"]: p for p in db.query("SELECT * FROM patients")}
    depts = {d["code"]: d for d in db.query("SELECT * FROM departments")}
    docs = db.query("SELECT * FROM staff WHERE role = 'doctor' ORDER BY id")
    im_doc = next(d for d in docs if d["department_id"] == depts["IM"]["id"])
    today = date.today().isoformat()
    queue = [("Ramesh", "senior", "called"), ("Arjun", "normal", "waiting"), (None, "normal", "waiting"),
             (None, "pregnant", "waiting"), (None, "normal", "waiting")]
    for n, (who, prio, status) in enumerate(queue, 1):
        db.insert("opd_tokens", {"token_date": today, "department_id": depts["IM"]["id"], "doctor_id": im_doc["id"],
                                 "token_no": n, "label": f"IM-{n:03d}", "patient_id": pats[who]["id"] if who else None,
                                 "priority": prio, "status": status, "room": im_doc["room"],
                                 "created_at": _now(hours=2 - n * 0.2),
                                 "called_at": _now(hours=0.1) if status == "called" else None}, commit=False)

    def bed(ward_type):
        return db.query("SELECT b.* FROM beds b JOIN wards w ON w.id = b.ward_id WHERE w.ward_type = ? "
                        "AND b.status = 'available' ORDER BY b.id LIMIT 1", (ward_type,), one=True)

    # 1) Self-pay dengue patient in a private room: deposit, running charges, verified CBC with low platelets
    fat, b1 = pats["Fatima"], bed("private") or bed("general")
    a1 = db.insert("admissions", {"patient_id": fat["id"], "bed_id": b1["id"], "attending_doctor_id": im_doc["id"],
                                  "reason": "Dengue fever with thrombocytopenia", "admitted_at": _now(days=2),
                                  "payer": "self"}, commit=False)
    db.update("beds", b1["id"], {"status": "occupied"}, commit=False)
    db.insert("deposits", {"admission_id": a1, "kind": "deposit", "amount": 20000, "method": "upi",
                           "reference": "UTR401234567890", "received_at": _now(days=2)}, commit=False)
    for code, desc, qty, price in (("IP-VISIT", "Consultant visit (in-patient)", 3, 800),
                                   ("NURSING", "Nursing charges per day", 2, 600)):
        db.insert("admission_charges", {"admission_id": a1, "item_type": "service", "code": code, "description": desc,
                                        "quantity": qty, "unit_price": price, "vat_rate": 0, "hsn_sac": "9993",
                                        "line_total": qty * price, "source": "manual", "posted_by": "billing",
                                        "posted_at": _now(days=1)}, commit=False)
    oid = db.insert("lab_orders", {"order_no": f"LAB-{datetime.now():%Y}-000001", "patient_id": fat["id"],
                                   "doctor_id": im_doc["id"], "admission_id": a1, "priority": "urgent", "status": "verified",
                                   "sample_id": f"S{datetime.now():%y%m%d}-00001", "clinical_notes": "Fever 5 days, ? dengue",
                                   "ordered_at": _now(days=2), "collected_at": _now(days=2), "resulted_at": _now(days=1, hours=20),
                                   "verified_at": _now(days=1, hours=19), "verified_by": "Dr. (Pathologist) demo"}, commit=False)
    tests = {t["code"]: t for t in db.query("SELECT * FROM lab_tests")}
    for code, val, txt, flag in (("HB", 11.2, None, "L"), ("WBC", 3.1, None, "L"), ("PLT", 62, None, "L"),
                                 ("NS1", None, "Positive", None)):
        db.insert("lab_order_items", {"order_id": oid, "test_id": tests[code]["id"], "result_value": val,
                                      "result_text": txt, "flag": flag, "resulted_at": _now(days=1, hours=20)}, commit=False)
        db.insert("admission_charges", {"admission_id": a1, "item_type": "lab", "code": code,
                                        "description": f"Lab: {tests[code]['name']}", "quantity": 1,
                                        "unit_price": tests[code]["price"], "vat_rate": 0, "hsn_sac": "9993",
                                        "line_total": tests[code]["price"], "source": "lab", "posted_by": "dr.sharma",
                                        "posted_at": _now(days=2)}, commit=False)

    # Schedule H1 register entry (cefixime dispensed last week)
    cef = db.query("SELECT * FROM medicines WHERE code = 'IN-0013'", one=True)
    ram = pats["Ramesh"]
    db.insert("schedule_register", {"ts": _now(days=6), "schedule": "H1", "medicine_id": cef["id"],
                                    "medicine_name": "Cefixime 200mg", "batch_no": f"0013A{datetime.now():%y}",
                                    "quantity": 10, "patient_id": ram["id"], "patient_name": "Ramesh Patil",
                                    "patient_address": "Flat 12, Shanti Niwas, Kothrud, Pune 411038",
                                    "prescriber_name": f"{im_doc['full_name']} ({im_doc['license_no']})"}, commit=False)

    # 2) PM-JAY appendicectomy: package admission, initial pre-auth approved
    sun, b2 = pats["Sunita"], bed("general")
    pkg = db.query("SELECT * FROM packages WHERE code = 'PMJ-SG-APPX'", one=True)
    gs_doc = next((d for d in docs if d["department_id"] == depts["GS"]["id"]), im_doc)
    a2 = db.insert("admissions", {"patient_id": sun["id"], "bed_id": b2["id"], "attending_doctor_id": gs_doc["id"],
                                  "reason": "Acute appendicitis - laparoscopic appendicectomy", "admitted_at": _now(days=1),
                                  "payer": "pmjay", "insurer_id": sun["insurer_id"], "package_id": pkg["id"]}, commit=False)
    db.update("beds", b2["id"], {"status": "occupied"}, commit=False)
    db.insert("preauths", {"admission_id": a2, "insurer_id": sun["insurer_id"], "stage": "initial",
                           "requested_amount": pkg["price"], "approved_amount": pkg["price"], "status": "approved",
                           "diagnosis": "Acute appendicitis", "icd10_codes": "K35.8", "reference": "PMJAY-PA-DEMO-0001",
                           "requested_at": _now(days=1), "decided_at": _now(hours=20)}, commit=False)
    db.get_db().commit()

"""Demo data for an Indian multi-specialty hospital (Pune, Maharashtra). All people, IDs
and registration numbers are fictional. Prices are illustrative INR amounts."""
from datetime import date, datetime, timedelta

from . import db
from .auth import create_user
from .india import make_aadhaar
from .seed import DEPARTMENTS, HINDI_DEPARTMENT_NAMES

# name, Hindi name, dept, specialty, languages, fee (INR), shift, working days (Mon-Sat; Sunday off)
DOCTORS = [
    ("Dr. Rajesh Sharma", "डॉ. राजेश शर्मा", "IM", "General Medicine (MD)", "hi,en,mr", 700, (9, 20), "0,1,2,3,4,5"),
    ("Dr. Sneha Kulkarni", "डॉ. स्नेहा कुलकर्णी", "IM", "Family Medicine", "mr,hi,en", 600, (9, 17), "0,1,2,3,4,5"),
    ("Dr. Arvind Menon", "डॉ. अरविंद मेनन", "CARD", "Cardiology (DM)", "en,ml,hi", 1200, (10, 18), "0,1,2,3,4,5"),
    ("Dr. Priya Deshmukh", "डॉ. प्रिया देशमुख", "PED", "Paediatrics", "mr,hi,en", 800, (9, 18), "0,1,2,3,4,5"),
    ("Dr. Meera Iyer", "डॉ. मीरा अय्यर", "OBG", "Obstetrics & Gynaecology", "en,ta,hi", 1000, (9, 17), "0,1,2,3,4,5"),
    ("Dr. Vikram Singh", "डॉ. विक्रम सिंह", "ORTH", "Orthopaedics", "hi,en,pa", 1000, (10, 18), "0,1,2,3,4,5"),
    ("Dr. Farah Khan", "डॉ. फ़राह ख़ान", "DERM", "Dermatology", "hi,ur,en,ar", 900, (11, 19), "0,1,2,3,4,5"),
    ("Dr. Suresh Reddy", "डॉ. सुरेश रेड्डी", "ENT", "ENT", "te,en,hi", 800, (10, 18), "0,1,2,3,4,5"),
    ("Dr. Anita Joshi", "डॉ. अनीता जोशी", "OPH", "Ophthalmology", "mr,hi,en", 800, (9, 17), "0,1,2,3,4,5"),
    ("Dr. Karan Mehta", "डॉ. करण मेहता", "NEURO", "Neurology (DM)", "gu,hi,en", 1200, (10, 18), "0,1,2,3,4"),
    ("Dr. Neha Gupta", "डॉ. नेहा गुप्ता", "GI", "Gastroenterology", "hi,en", 1100, (10, 18), "0,1,2,3,4,5"),
    ("Dr. Rohan Bose", "डॉ. रोहन बोस", "PSY", "Psychiatry", "bn,hi,en", 1200, (11, 19), "0,1,2,3,4"),
    ("Dr. Aisha Siddiqui", "डॉ. आयशा सिद्दीकी", "DENT", "Dental Surgery (MDS)", "hi,ur,en,ar", 500, (10, 20), "0,1,2,3,4,5"),
    ("Dr. Amit Patil", "डॉ. अमित पाटिल", "URO", "Urology", "mr,hi,en", 1100, (10, 18), "0,1,2,3,4,5"),
    ("Dr. Sanjay Rao", "डॉ. संजय राव", "GS", "General Surgery", "kn,hi,en", 1000, (9, 17), "0,1,2,3,4,5"),
    ("Dr. Kavita Nair", "डॉ. कविता नायर", "EM", "Emergency Medicine", "ml,hi,en", 0, (0, 24), "0,1,2,3,4,5,6"),
]

# name, payer code, co-pay %, pre-authorisation needed above (INR)
INSURERS = [
    ("PM-JAY (Ayushman Bharat)", "PMJAY", 0, 0),
    ("CGHS", "CGHS", 0, 25000),
    ("Private health insurer via TPA (demo)", "TPA01", 10, 10000),
]

# code, description, price INR, category (healthcare services are GST-exempt; cosmetic = 18%)
SERVICES = [
    ("OPD-NEW", "OPD consultation - new patient", 700, "exempt"),
    ("OPD-FU", "OPD follow-up consultation", 400, "exempt"),
    ("ER-VISIT", "Emergency consultation", 1500, "exempt"),
    ("LAB-CBC", "Complete blood count (CBC)", 350, "exempt"),
    ("LAB-LFT", "Liver function test", 700, "exempt"),
    ("LAB-HBA1C", "HbA1c", 500, "exempt"),
    ("LAB-VITD", "Vitamin D (25-OH)", 1200, "exempt"),
    ("RAD-CXR", "Chest X-ray PA view", 600, "exempt"),
    ("CARD-ECG", "ECG", 300, "exempt"),
    ("VAC-ADMIN", "Vaccine administration", 100, "exempt"),
    ("IP-VISIT", "Consultant visit (in-patient)", 800, "exempt"),
    ("NURSING", "Nursing charges per day", 600, "exempt"),
    ("OT-MINOR", "Operation theatre - minor procedure", 5000, "exempt"),
    ("OXYGEN", "Oxygen per hour", 150, "exempt"),
    ("RMO", "RMO / duty doctor charges per day", 500, "exempt"),
    ("COS-LASER", "Laser hair removal session (cosmetic)", 3000, "standard"),
    ("COS-DERMA", "Dermabrasion (cosmetic)", 8000, "standard"),
]

# code, name, generic, form, strength, unit price INR, stock, reorder level, GST rate
MEDICINES = [
    ("IN-0001", "Paracetamol 650mg", "paracetamol", "tablet", "650mg", 2.0, 2000, 300, 0.05),
    ("IN-0002", "Amoxicillin 500mg", "amoxicillin", "capsule", "500mg", 6.0, 600, 100, 0.05),
    ("IN-0003", "Ibuprofen 400mg", "ibuprofen", "tablet", "400mg", 1.5, 800, 150, 0.05),
    ("IN-0004", "Aspirin 75mg", "aspirin", "tablet", "75mg", 0.8, 900, 150, 0.05),
    ("IN-0005", "Warfarin 5mg", "warfarin", "tablet", "5mg", 3.0, 120, 40, 0.05),
    ("IN-0006", "Pantoprazole 40mg", "pantoprazole", "tablet", "40mg", 4.0, 700, 120, 0.05),
    ("IN-0007", "Metformin 500mg", "metformin", "tablet", "500mg", 1.2, 40, 200, 0.05),
    ("IN-0008", "Atorvastatin 10mg", "atorvastatin", "tablet", "10mg", 5.0, 500, 100, 0.05),
    ("IN-0009", "Salbutamol inhaler", "salbutamol", "inhaler", "100mcg", 180.0, 40, 15, 0.05),
    ("IN-0010", "Cetirizine 10mg", "cetirizine", "tablet", "10mg", 1.5, 600, 100, 0.05),
    ("IN-0011", "Clarithromycin 500mg", "clarithromycin", "tablet", "500mg", 35.0, 150, 30, 0.05),
    ("IN-0012", "Osimertinib 80mg (life-saving, GST nil)", "osimertinib", "tablet", "80mg", 2500.0, 30, 10, 0.0),
]

# name, type, gender policy, daily rate INR, beds. Non-ICU rooms above Rs 5,000/day attract 5% GST.
WARDS = [
    ("General Ward Male", "general", "male", 1500, 12),
    ("General Ward Female", "general", "female", 1500, 12),
    ("ICU", "icu", "mixed", 12000, 6),
    ("Maternity Ward", "maternity", "female", 3000, 8),
    ("Paediatric Ward", "pediatric", "mixed", 2000, 8),
    ("Private Rooms", "private", "mixed", 6500, 8),
    ("Isolation Ward", "isolation", "mixed", 4000, 4),
]

# first, last, gender, dob, phone, lang, allergy, chronic, insurer index (None = self-pay), ABHA, state, Aadhaar body
PATIENTS = [
    ("Ramesh", "Patil", "M", "1972-03-14", "9822012345", "hi", "penicillin", "hypertension", 1, "91123456780001",
     "Maharashtra", "23412341234"),
    ("Sunita", "Verma", "F", "1988-11-02", "9876501234", "hi", None, None, 0, "91123456780002", "Maharashtra", None),
    ("Arjun", "Nair", "M", "1979-07-21", "9845098450", "en", None, "type 2 diabetes", 2, "91123456780003", "Karnataka",
     None),
    ("Fatima", "Shaikh", "F", "1993-01-30", "9930099300", "hi", "sulfa", None, None, None, "Maharashtra", None),
    ("Aarav", "Kulkarni", "M", "2019-05-10", "9765097650", "en", None, "asthma", 2, "91123456780005", "Maharashtra",
     None),
]


ADDRESSES = {  # fictional
    "Ramesh": "Flat 12, Shanti Niwas, Kothrud, Pune 411038", "Sunita": "House 7, Gokhale Nagar, Pune 411016",
    "Arjun": "B-504, Lake View Towers, Baner, Pune 411045", "Fatima": "22 Camp Road, Pune 411001",
    "Aarav": "C-9, Sahakar Colony, Aundh, Pune 411007",
}


def seed_india():
    dept_ids = {}
    for code, en, ar in DEPARTMENTS:
        dept_ids[code] = db.insert("departments", {"code": code, "name_en": en, "name_ar": ar,
                                                   "name_hi": HINDI_DEPARTMENT_NAMES.get(code)}, commit=False)
    lic_exp = (date.today() + timedelta(days=900)).isoformat()
    doctor_ids = []
    for i, (name, hi, dept, spec, langs, fee, shift, days) in enumerate(DOCTORS, 1):
        doctor_ids.append(db.insert("staff", {
            "full_name": name, "full_name_ar": None, "role": "doctor", "department_id": dept_ids[dept], "specialty": spec,
            "license_no": f"MMC-{2008 + i % 10}/{i:02d}/{4000 + i}",  # State Medical Council registration (fictional)
            "license_expiry": (date.today() + timedelta(days=30)).isoformat() if i == 6 else lic_exp,
            "languages": langs, "consultation_fee": fee, "shift_start": shift[0], "shift_end": shift[1],
            "working_days": days, "phone": f"+9198{10000000 + i:08d}", "email": f"doctor{i}@hospital.example",
        }, commit=False))
    nurse = db.insert("staff", {"full_name": "Anjali Pawar", "role": "nurse", "department_id": dept_ids["IM"],
                                "license_no": "MNC-N-120001", "license_expiry": lic_exp, "languages": "mr,hi,en"}, commit=False)
    pharm = db.insert("staff", {"full_name": "Imran Sayyed", "role": "pharmacist", "license_no": "MSPC-PH-88001",
                                "license_expiry": lic_exp, "languages": "hi,mr,ur,en"}, commit=False)
    recep = db.insert("staff", {"full_name": "Pooja Jadhav", "role": "receptionist", "languages": "mr,hi,en"}, commit=False)
    bill = db.insert("staff", {"full_name": "Nikhil Shah", "role": "billing", "languages": "gu,hi,en"}, commit=False)

    insurer_ids = [db.insert("insurers", {"name": n, "payer_code": c, "default_copay_pct": cp, "requires_preauth_over": pa},
                             commit=False) for n, c, cp, pa in INSURERS]
    for code, desc, price, cat in SERVICES:
        db.insert("services", {"code": code, "description": desc, "price": price, "vat_category": cat}, commit=False)
    for code, name, gen, form, strength, price, qty, reorder, gst in MEDICINES:
        mid = db.insert("medicines", {"code": code, "name": name, "generic_name": gen, "form": form, "strength": strength,
                                      "unit_price": price, "stock_qty": qty, "reorder_level": reorder, "tax_rate": gst,
                                      "expiry_date": (date.today() + timedelta(days=45 if code == "IN-0011" else 540)).isoformat(),
                                      "mohap_registered": 1}, commit=False)
        for d in range(1, 31, 3):
            db.insert("stock_movements", {"medicine_id": mid, "change": -max(1, reorder // 10), "reason": "dispensed",
                                          "ts": (datetime.now() - timedelta(days=d)).isoformat(timespec="seconds")},
                      commit=False)
    for wname, wtype, gender, rate, count in WARDS:
        wid = db.insert("wards", {"name": wname, "ward_type": wtype, "gender_policy": gender, "daily_rate": rate}, commit=False)
        prefix = "".join(w[0] for w in wname.split())[:3].upper()
        for b in range(1, count + 1):
            db.insert("beds", {"ward_id": wid, "bed_no": f"{prefix}-{b:02d}"}, commit=False)

    patient_ids = []
    for i, (fn, ln, g, dob, phone, lang, allergy, chronic, ins, abha, state, aadhaar) in enumerate(PATIENTS, 1):
        row = {"mrn": f"MRN{datetime.now():%y}{i:06d}", "first_name": fn, "last_name": ln, "gender": g, "dob": dob,
               "phone": "+91" + phone, "nationality": "Indian", "state": state, "emirate": None,
               "preferred_language": lang, "allergies": allergy, "chronic_conditions": chronic,
               "abha_number": f"{abha[:2]}-{abha[2:6]}-{abha[6:10]}-{abha[10:]}" if abha else None,
               "abha_address": f"{fn.lower()}.{ln.lower()}@abdm" if abha else None,
               "address": ADDRESSES.get(fn),
               "aadhaar_last4": make_aadhaar(aadhaar)[-4:] if aadhaar else None,
               "hie_consent": 1}
        if ins is not None:
            row.update({"insurer_id": insurer_ids[ins], "insurance_expiry": (date.today() + timedelta(days=300)).isoformat()})
            if INSURERS[ins][1] == "PMJAY":
                row["pmjay_id"] = f"PMJAY-MH-{100000 + i}"
            else:
                row["insurance_member_id"] = f"POL-{200000 + i}"
        patient_ids.append(db.insert("patients", row, commit=False))

    base = datetime.now().replace(hour=10, minute=0, second=0, microsecond=0)
    history = [(0, 0, "completed"), (0, 0, "completed"), (1, 1, "no_show"), (1, 1, "no_show"), (2, 2, "completed")]
    for k, (p, d, status) in enumerate(history):
        start = base - timedelta(days=7 * (k + 1))
        db.insert("appointments", {"patient_id": patient_ids[p], "doctor_id": doctor_ids[d],
                                   "department_id": dept_ids[DOCTORS[d][2]], "start_time": start.isoformat(timespec="minutes"),
                                   "end_time": (start + timedelta(minutes=20)).isoformat(timespec="minutes"),
                                   "status": status, "reason": "follow-up"}, commit=False)
    db.get_db().commit()

    demo = {"enforce_policy": False}  # demo passwords only; production refuses to seed
    create_user("admin", "Admin@12345", "System Administrator", "admin", **demo)
    create_user("dr.sharma", "Demo@12345", DOCTORS[0][0], "doctor", doctor_ids[0], **demo)
    create_user("nurse.anjali", "Demo@12345", "Anjali Pawar", "nurse", nurse, **demo)
    create_user("reception", "Demo@12345", "Pooja Jadhav", "receptionist", recep, **demo)
    create_user("pharmacy", "Demo@12345", "Imran Sayyed", "pharmacist", pharm, **demo)
    create_user("billing", "Demo@12345", "Nikhil Shah", "billing", bill, **demo)
    from .seed_workflow import seed_workflow
    seed_workflow("IN", "Sneha Kulkarni")
    return True

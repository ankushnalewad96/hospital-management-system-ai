"""Demo data for a Dubai multi-specialty hospital. All people and IDs are fictional."""
from datetime import date, datetime, timedelta

from . import db
from .auth import create_user
from .uae import make_emirates_id

DEPARTMENTS = [
    ("EM", "Emergency", "الطوارئ"),
    ("IM", "Internal Medicine / General Practice", "الطب الباطني / الطب العام"),
    ("CARD", "Cardiology", "أمراض القلب"),
    ("PED", "Pediatrics", "طب الأطفال"),
    ("OBG", "Obstetrics & Gynecology", "النساء والولادة"),
    ("ORTH", "Orthopedics", "العظام"),
    ("DERM", "Dermatology", "الأمراض الجلدية"),
    ("ENT", "ENT", "الأنف والأذن والحنجرة"),
    ("OPH", "Ophthalmology", "طب العيون"),
    ("NEURO", "Neurology", "الأعصاب"),
    ("GI", "Gastroenterology", "الجهاز الهضمي"),
    ("PSY", "Psychiatry", "الطب النفسي"),
    ("DENT", "Dental", "طب الأسنان"),
    ("URO", "Urology", "المسالك البولية"),
    ("GS", "General Surgery", "الجراحة العامة"),
]

# name, arabic name, dept, specialty, languages, fee, shift, working days
DOCTORS = [
    ("Dr. Ahmed Al Mansoori", "د. أحمد المنصوري", "IM", "Family Medicine", "ar,en", 300, (8, 20), "0,1,2,3,4,5"),
    ("Dr. Priya Nair", "د. بريا ناير", "IM", "Internal Medicine", "en,hi,ml", 300, (8, 16), "0,1,2,3,4"),
    ("Dr. Omar Haddad", "د. عمر حداد", "CARD", "Interventional Cardiology", "ar,en,fr", 550, (9, 17), "0,1,2,3,4"),
    ("Dr. Sara Khalil", "د. سارة خليل", "PED", "Pediatrics", "ar,en", 350, (8, 18), "0,1,2,3,4,5"),
    ("Dr. Fatima Al Zaabi", "د. فاطمة الزعابي", "OBG", "Obstetrics", "ar,en", 450, (8, 16), "0,1,2,3,4"),
    ("Dr. James Miller", "د. جيمس ميلر", "ORTH", "Sports Medicine", "en", 500, (9, 17), "0,1,2,3,4"),
    ("Dr. Leila Rahimi", "د. ليلى رحيمي", "DERM", "Dermatology", "en,fa,ar", 400, (10, 18), "0,1,2,3,5"),
    ("Dr. Rajesh Kumar", "د. راجيش كومار", "ENT", "Otolaryngology", "en,hi", 400, (9, 17), "0,1,2,3,4"),
    ("Dr. Hana Yousef", "د. هناء يوسف", "OPH", "Ophthalmology", "ar,en", 400, (9, 17), "0,1,2,3,4"),
    ("Dr. Khalid Saeed", "د. خالد سعيد", "NEURO", "Neurology", "ar,en", 550, (9, 17), "0,1,2,3,4"),
    ("Dr. Maria Santos", "د. ماريا سانتوس", "GI", "Gastroenterology", "en,tl", 500, (9, 17), "0,1,2,3,4"),
    ("Dr. Yousef Ali", "د. يوسف علي", "PSY", "Psychiatry", "ar,en,ur", 600, (10, 18), "0,1,2,3,4"),
    ("Dr. Aisha Rahman", "د. عائشة رحمن", "DENT", "General Dentistry", "en,ur,ar", 250, (9, 21), "0,1,2,3,4,5"),
    ("Dr. Tariq Hassan", "د. طارق حسن", "URO", "Urology", "ar,en", 500, (9, 17), "0,1,2,3,4"),
    ("Dr. Michael Chen", "د. مايكل تشن", "GS", "General Surgery", "en,zh", 550, (8, 16), "0,1,2,3,4"),
    ("Dr. Noura Al Hashimi", "د. نورة الهاشمي", "EM", "Emergency Medicine", "ar,en", 0, (0, 24), "0,1,2,3,4,5,6"),
]

INSURERS = [
    ("Gulf Health Insurance (demo)", "INS001", 20, 1000),
    ("Emirates Care Insurance (demo)", "INS002", 10, 1500),
    ("Government Enhanced Plan (demo)", "INS003", 0, 5000),
]

SERVICES = [
    ("99203", "New patient consultation", 300, "zero"),
    ("99213", "Follow-up consultation", 200, "zero"),
    ("99283", "Emergency department visit", 650, "zero"),
    ("85025", "Complete blood count (CBC)", 90, "zero"),
    ("80053", "Comprehensive metabolic panel", 180, "zero"),
    ("83036", "HbA1c", 120, "zero"),
    ("82306", "Vitamin D (25-OH)", 150, "zero"),
    ("71046", "Chest X-ray, 2 views", 250, "zero"),
    ("93000", "Electrocardiogram (ECG)", 150, "zero"),
    ("90471", "Vaccine administration", 50, "zero"),
    ("15780", "Dermabrasion (cosmetic)", 1200, "standard"),
    ("17999-COS", "Laser hair removal session (cosmetic)", 600, "standard"),
    ("MED-CERT", "Medical certificate / report", 100, "standard"),
]

MEDICINES = [
    ("DDC-0001", "Panadol 500mg", "paracetamol", "tablet", "500mg", 0.5, 500, 100, 1),
    ("DDC-0002", "Amoxil 500mg", "amoxicillin", "capsule", "500mg", 1.2, 200, 50, 1),
    ("DDC-0003", "Brufen 400mg", "ibuprofen", "tablet", "400mg", 0.8, 300, 60, 1),
    ("DDC-0004", "Aspirin 81mg", "aspirin", "tablet", "81mg", 0.3, 400, 80, 1),
    ("DDC-0005", "Warfarin 5mg", "warfarin", "tablet", "5mg", 0.9, 60, 30, 1),
    ("DDC-0006", "Omeprazole 20mg", "omeprazole", "capsule", "20mg", 1.0, 250, 50, 1),
    ("DDC-0007", "Glucophage 500mg", "metformin", "tablet", "500mg", 0.6, 15, 60, 1),
    ("DDC-0008", "Lipitor 20mg", "atorvastatin", "tablet", "20mg", 2.5, 180, 40, 1),
    ("DDC-0009", "Ventolin Inhaler", "salbutamol", "inhaler", "100mcg", 22.0, 25, 10, 1),
    ("DDC-0010", "Zyrtec 10mg", "cetirizine", "tablet", "10mg", 1.1, 150, 30, 1),
    ("DDC-0011", "Klacid 500mg", "clarithromycin", "tablet", "500mg", 4.5, 80, 20, 1),
    ("SUP-0001", "Multivitamin Gummies", "multivitamin", "gummy", "-", 1.5, 100, 20, 0),
]

WARDS = [
    ("General Male", "general", "male", 600, 10),
    ("General Female", "general", "female", 600, 10),
    ("ICU", "icu", "mixed", 3500, 6),
    ("Maternity", "maternity", "female", 1200, 8),
    ("Pediatric", "pediatric", "mixed", 800, 8),
    ("Private Suites", "private", "mixed", 2000, 6),
    ("Isolation", "isolation", "mixed", 1500, 4),
]

PATIENTS = [
    ("Mohammed", "Al Ketbi", "محمد الكتبي", "M", "1985-04-12", 1985, 1234567, "Emirati", "0501234567", "ar", "penicillin", "hypertension", 0),
    ("Anita", "Sharma", "أنيتا شارما", "F", "1992-09-30", 1992, 7654321, "Indian", "0559876543", "en", None, None, 1),
    ("John", "Smith", "جون سميث", "M", "1978-01-05", 1978, 1112223, "British", "0524445566", "en", None, "type 2 diabetes", 0),
    ("Mariam", "Saleh", "مريم صالح", "F", "1990-06-21", 1990, 3334445, "Egyptian", "0567778899", "ar", "sulfa", None, 1),
    ("Yusuf", "Khan", "يوسف خان", "M", "2018-03-15", 2018, 5556667, "Pakistani", "0543332211", "en", None, "asthma", 0),
]


HINDI_DEPARTMENT_NAMES = {
    "EM": "इमरजेंसी", "IM": "जनरल मेडिसिन", "CARD": "हृदय रोग (कार्डियोलॉजी)", "PED": "बाल रोग",
    "OBG": "स्त्री एवं प्रसूति रोग", "ORTH": "हड्डी रोग (ऑर्थोपेडिक्स)", "DERM": "त्वचा रोग", "ENT": "नाक, कान, गला (ENT)",
    "OPH": "नेत्र रोग", "NEURO": "न्यूरोलॉजी", "GI": "पेट रोग (गैस्ट्रो)", "PSY": "मनोरोग", "DENT": "दंत चिकित्सा",
    "URO": "मूत्र रोग (यूरोलॉजी)", "GS": "जनरल सर्जरी",
}


def seed_if_empty():
    if db.query("SELECT COUNT(*) AS n FROM departments", one=True)["n"]:
        return False
    from . import market
    if market.current().code == "IN":
        from .seed_in import seed_india
        return seed_india()
    dept_ids = {}
    for code, en, ar in DEPARTMENTS:
        dept_ids[code] = db.insert("departments", {"code": code, "name_en": en, "name_ar": ar,
                                                   "name_hi": HINDI_DEPARTMENT_NAMES.get(code)}, commit=False)

    lic_exp = (date.today() + timedelta(days=400)).isoformat()
    doctor_ids = []
    for i, (name, ar, dept, spec, langs, fee, shift, days) in enumerate(DOCTORS, 1):
        doctor_ids.append(db.insert("staff", {
            "full_name": name, "full_name_ar": ar, "role": "doctor", "department_id": dept_ids[dept], "specialty": spec,
            "license_no": f"DHA-P-{1000000 + i}",
            "license_expiry": (date.today() + timedelta(days=30)).isoformat() if i == 6 else lic_exp,
            "languages": langs, "consultation_fee": fee, "shift_start": shift[0], "shift_end": shift[1],
            "working_days": days, "phone": f"+97150{1000000 + i}", "email": f"doctor{i}@hospital.example",
        }, commit=False))
    nurse = db.insert("staff", {"full_name": "Fatima Begum", "role": "nurse", "department_id": dept_ids["IM"],
                                "license_no": "DHA-N-2000001", "license_expiry": lic_exp, "languages": "en,ar,bn"}, commit=False)
    pharm = db.insert("staff", {"full_name": "Ravi Menon", "role": "pharmacist", "license_no": "DHA-PH-3000001",
                                "license_expiry": lic_exp, "languages": "en,ml,hi"}, commit=False)
    recep = db.insert("staff", {"full_name": "Grace Dela Cruz", "role": "receptionist", "languages": "en,tl"}, commit=False)
    bill = db.insert("staff", {"full_name": "Hassan Qureshi", "role": "billing", "languages": "en,ur,ar"}, commit=False)

    insurer_ids = [db.insert("insurers", {"name": n, "payer_code": c, "default_copay_pct": cp, "requires_preauth_over": pa},
                             commit=False) for n, c, cp, pa in INSURERS]
    for code, desc, price, vat in SERVICES:
        db.insert("services", {"code": code, "description": desc, "price": price, "vat_category": vat}, commit=False)

    for code, name, gen, form, strength, price, qty, reorder, reg in MEDICINES:
        mid = db.insert("medicines", {"code": code, "name": name, "generic_name": gen, "form": form, "strength": strength,
                                      "unit_price": price, "stock_qty": qty, "reorder_level": reorder,
                                      "expiry_date": (date.today() + timedelta(days=45 if code == "DDC-0011" else 540)).isoformat(),
                                      "mohap_registered": reg}, commit=False)
        # 30 days of synthetic consumption history for forecasting
        for d in range(1, 31, 3):
            ts = (datetime.now() - timedelta(days=d)).isoformat(timespec="seconds")
            db.insert("stock_movements", {"medicine_id": mid, "change": -max(1, reorder // 10), "reason": "dispensed",
                                          "ts": ts}, commit=False)

    for wname, wtype, gender, rate, count in WARDS:
        wid = db.insert("wards", {"name": wname, "ward_type": wtype, "gender_policy": gender, "daily_rate": rate}, commit=False)
        for b in range(1, count + 1):
            db.insert("beds", {"ward_id": wid, "bed_no": f"{wname[:3].upper()}-{b:02d}"}, commit=False)

    patient_ids = []
    for i, (fn, ln, ar, g, dob, y, serial, nat, phone, lang, allergy, chronic, ins) in enumerate(PATIENTS, 1):
        patient_ids.append(db.insert("patients", {
            "mrn": f"MRN{datetime.now():%y}{i:06d}", "first_name": fn, "last_name": ln, "full_name_ar": ar, "gender": g,
            "dob": dob, "emirates_id": make_emirates_id(y, serial), "nationality": nat, "phone": "+971" + phone[1:],
            "emirate": "Dubai", "preferred_language": lang, "allergies": allergy, "chronic_conditions": chronic,
            "insurer_id": insurer_ids[ins], "insurance_member_id": f"MEM-{100000 + i}",
            "insurance_expiry": (date.today() + timedelta(days=200)).isoformat(), "hie_consent": 1,
        }, commit=False))

    # Past visits (gives the no-show model some history)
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
    create_user("dr.ahmed", "Demo@12345", DOCTORS[0][0], "doctor", doctor_ids[0], **demo)
    create_user("nurse.fatima", "Demo@12345", "Fatima Begum", "nurse", nurse, **demo)
    create_user("reception", "Demo@12345", "Grace Dela Cruz", "receptionist", recep, **demo)
    create_user("pharmacy", "Demo@12345", "Ravi Menon", "pharmacist", pharm, **demo)
    create_user("billing", "Demo@12345", "Hassan Qureshi", "billing", bill, **demo)
    from .seed_workflow import seed_workflow
    seed_workflow("AE", "Maria Santos")
    return True

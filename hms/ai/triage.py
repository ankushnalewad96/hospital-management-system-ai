"""Rule-based symptom triage (ESI-style 1-5) with department routing.

Level 1 = resuscitation, 2 = emergent, 3 = urgent, 4 = less urgent, 5 = non-urgent.
This is decision *support* for front-desk and chatbot routing - a clinician
must confirm every triage decision.
"""
import re
from dataclasses import dataclass, field

DISCLAIMER = (
    "Automated triage is decision support only and is not a diagnosis. "
    "A licensed clinician must review. In an emergency call 998."
)
DISCLAIMER_AR = "الفرز الآلي للمساعدة فقط وليس تشخيصاً طبياً. في حالات الطوارئ اتصل بالرقم 998."

LEVEL_LABELS = {1: "Resuscitation", 2: "Emergent", 3: "Urgent", 4: "Less urgent", 5: "Non-urgent"}
LEVEL_LABELS_AR = {1: "إنعاش فوري", 2: "طارئ", 3: "عاجل", 4: "أقل إلحاحاً", 5: "غير عاجل"}


@dataclass
class Rule:
    name: str
    keywords: list
    level: int
    department: str
    red_flag: bool = False
    keywords_ar: list = field(default_factory=list)


RULES = [
    # --- Level 1/2: emergencies ---
    Rule("cardiac arrest / unresponsive", ["unconscious", "unresponsive", "not breathing", "no pulse", "collapsed"], 1, "EM", True,
         ["فاقد الوعي", "لا يتنفس", "مغمى عليه"]),
    Rule("severe breathing difficulty", ["can't breathe", "cannot breathe", "choking", "severe shortness of breath", "blue lips", "gasping"], 1, "EM", True,
         ["لا أستطيع التنفس", "اختناق", "ضيق شديد في التنفس"]),
    Rule("possible heart attack", ["chest pain", "chest tightness", "pressure in chest", "pain radiating to arm", "heart attack"], 2, "EM", True,
         ["ألم في الصدر", "الم في الصدر", "ضيق في الصدر", "نوبة قلبية"]),
    Rule("possible stroke", ["face drooping", "slurred speech", "one side weak", "sudden numbness", "stroke", "sudden confusion"], 1, "EM", True,
         ["جلطة", "سكتة", "تلعثم", "تنميل مفاجئ"]),
    Rule("severe bleeding", ["heavy bleeding", "bleeding won't stop", "vomiting blood", "coughing blood", "blood in vomit"], 2, "EM", True,
         ["نزيف شديد", "تقيؤ دم"]),
    Rule("anaphylaxis", ["throat swelling", "swollen tongue", "anaphylaxis", "severe allergic reaction"], 1, "EM", True,
         ["تورم الحلق", "حساسية شديدة"]),
    Rule("seizure", ["seizure", "convulsion", "fitting"], 2, "EM", True, ["تشنج", "نوبة صرع"]),
    Rule("major trauma", ["car accident", "fell from height", "head injury", "severe burn", "stab", "gunshot"], 2, "EM", True,
         ["حادث سيارة", "إصابة في الرأس", "حرق شديد"]),
    Rule("suicidal thoughts", ["suicide", "kill myself", "end my life", "self harm", "self-harm"], 2, "PSY", True,
         ["انتحار", "أقتل نفسي", "إيذاء النفس"]),
    Rule("pregnancy emergency", ["pregnant and bleeding", "waters broke", "labour pain", "labor pain", "contractions"], 2, "OBG", True,
         ["حامل ونزيف", "طلق", "انقباضات"]),
    Rule("high fever in infant", ["baby fever", "infant fever", "newborn fever"], 2, "PED", True, ["حرارة رضيع", "حمى عند الرضيع"]),

    # --- Level 3: urgent ---
    Rule("severe abdominal pain", ["severe abdominal pain", "severe stomach pain", "appendix", "appendicitis"], 3, "GS", False,
         ["ألم شديد في البطن"]),
    Rule("high fever", ["high fever", "fever 39", "fever 40", "fever for 3 days", "fever for three days"], 3, "IM", False,
         ["حرارة عالية", "حمى شديدة"]),
    Rule("fracture", ["broken bone", "fracture", "can't walk", "cannot move my arm", "dislocated"], 3, "ORTH", False,
         ["كسر", "خلع"]),
    Rule("asthma attack", ["asthma attack", "wheezing"], 3, "IM", False, ["نوبة ربو", "صفير"]),
    Rule("dehydration", ["severe vomiting", "can't keep fluids", "severe diarrhea", "severe diarrhoea", "dehydrated"], 3, "IM", False,
         ["جفاف", "قيء شديد", "إسهال شديد"]),
    Rule("palpitations", ["palpitations", "heart racing", "irregular heartbeat"], 3, "CARD", False, ["خفقان"]),
    Rule("eye injury", ["eye injury", "chemical in eye", "sudden vision loss"], 3, "OPH", False, ["إصابة في العين", "فقدان البصر"]),

    # --- Level 4: less urgent ---
    Rule("fever / flu", ["fever", "flu", "cold", "cough", "sore throat", "runny nose", "body ache"], 4, "IM", False,
         ["حرارة", "حمى", "زكام", "كحة", "سعال", "التهاب الحلق", "انفلونزا"]),
    Rule("stomach upset", ["stomach pain", "abdominal pain", "diarrhea", "diarrhoea", "vomiting", "nausea", "constipation", "acidity", "heartburn"], 4, "GI", False,
         ["ألم في المعدة", "إسهال", "قيء", "غثيان", "حموضة"]),
    Rule("ear/nose/throat", ["ear pain", "earache", "sinus", "tonsil", "hearing loss", "nose bleed"], 4, "ENT", False,
         ["ألم في الأذن", "جيوب أنفية", "لوز"]),
    Rule("musculoskeletal", ["back pain", "knee pain", "joint pain", "sprain", "neck pain", "shoulder pain"], 4, "ORTH", False,
         ["ألم الظهر", "ألم الركبة", "ألم المفاصل", "التواء"]),
    Rule("urinary", ["burning urine", "painful urination", "urine infection", "uti", "kidney stone", "blood in urine"], 4, "URO", False,
         ["حرقة في البول", "التهاب المسالك", "حصوة"]),
    Rule("headache", ["headache", "migraine", "dizziness", "dizzy"], 4, "NEURO", False, ["صداع", "دوخة", "شقيقة"]),
    Rule("eye problem", ["red eye", "eye pain", "blurred vision", "itchy eyes"], 4, "OPH", False, ["احمرار العين", "ألم في العين", "زغللة"]),
    Rule("pregnancy care", ["pregnant", "pregnancy", "missed period", "antenatal"], 4, "OBG", False, ["حامل", "حمل", "تأخر الدورة"]),
    Rule("child illness", ["my child", "my son", "my daughter", "baby", "toddler"], 4, "PED", False, ["طفلي", "ابني", "ابنتي", "رضيع"]),
    Rule("mental health", ["anxiety", "depression", "can't sleep", "insomnia", "stress", "panic"], 4, "PSY", False,
         ["قلق", "اكتئاب", "أرق", "توتر"]),
    Rule("heart follow-up", ["blood pressure", "hypertension", "cholesterol", "heart"], 4, "CARD", False, ["ضغط الدم", "الكوليسترول", "القلب"]),

    # --- Level 5: routine ---
    Rule("skin", ["rash", "acne", "eczema", "itching", "skin", "hair loss", "mole"], 5, "DERM", False,
         ["طفح", "حب الشباب", "أكزيما", "حكة", "تساقط الشعر"]),
    Rule("dental", ["tooth", "teeth", "toothache", "gum", "dental", "braces"], 5, "DENT", False, ["سن", "أسنان", "ضرس", "لثة"]),
    Rule("routine check", ["checkup", "check-up", "check up", "medical test", "blood test", "vaccination", "vaccine", "follow up", "prescription refill", "diabetes"], 5, "IM", False,
         ["فحص", "تحليل دم", "تطعيم", "متابعة", "سكري"]),
]

ADVICE = {
    1: "Call 998 now or go to the nearest Emergency Department immediately. Do not wait for an appointment.",
    2: "Go to the Emergency Department now. If symptoms worsen call 998.",
    3: "You should be seen today. We will offer the earliest same-day slot or urgent care.",
    4: "Book an appointment within 1-2 days. Seek urgent care if symptoms get worse.",
    5: "Book a routine appointment at a time that suits you.",
}
ADVICE_AR = {
    1: "اتصل بالرقم 998 فوراً أو توجه إلى أقرب قسم طوارئ. لا تنتظر موعداً.",
    2: "توجه إلى قسم الطوارئ الآن. إذا ساءت الأعراض اتصل بالرقم 998.",
    3: "يجب أن يتم فحصك اليوم. سنقترح أقرب موعد متاح اليوم.",
    4: "احجز موعداً خلال يوم أو يومين، وراجع الطوارئ إذا ساءت الأعراض.",
    5: "احجز موعداً روتينياً في الوقت المناسب لك.",
}


def _norm(text):
    text = (text or "").lower()
    text = text.replace("’", "'")
    # Arabic normalisation: unify alef/hamza forms, strip diacritics
    text = re.sub(r"[ً-ْ]", "", text)
    text = re.sub(r"[إأآ]", "ا", text)
    return re.sub(r"\s+", " ", text)


def _contains(text, kw):
    kw = _norm(kw)
    if re.search(r"[a-z]", kw):
        return re.search(r"(?<![a-z])" + re.escape(kw) + r"(?![a-z])", text) is not None
    return kw in text


def triage(text, age=None, pregnant=False, lang="en"):
    """Return a triage dict for free-text symptoms."""
    t = _norm(text)
    matches = []
    for rule in RULES:
        if any(_contains(t, kw) for kw in rule.keywords + rule.keywords_ar):
            matches.append(rule)

    temp = re.search(r"(3[89]|4[0-2])(?:[.,]\d)?\s*(?:°|c|degrees|درجة)", t)

    if not matches:
        level, dept, primary = 5, "IM", None
    else:
        primary = min(matches, key=lambda r: r.level)
        level, dept = primary.level, primary.department

    # Modifiers
    if any(r.name == "child illness" for r in matches) and dept not in ("EM", "PSY", "OBG"):
        dept = "PED"  # "my son / my child ..." -> pediatrics unless it is an emergency
    if temp and float(temp.group(1)) >= 39 and level > 3:
        level = 3
    if age is not None:
        if age < 1 and any(r.name in ("fever / flu", "high fever") for r in matches):
            level, dept = min(level, 2), "PED"
        elif age < 14 and dept in ("IM", "GI", "ENT", "DERM"):
            dept = "PED"
        if age >= 65 and level == 4 and any(r.department in ("CARD", "IM") for r in matches):
            level = 3
    if pregnant and dept in ("IM", "GI") and level >= 4:
        dept = "OBG"

    red_flags = [r.name for r in matches if r.red_flag]
    ar = lang == "ar"
    return {
        "level": level,
        "label": (LEVEL_LABELS_AR if ar else LEVEL_LABELS)[level],
        "department_code": dept,
        "emergency": level <= 2,
        "matched": [r.name for r in matches],
        "red_flags": red_flags,
        "advice": (ADVICE_AR if ar else ADVICE)[level],
        "disclaimer": DISCLAIMER_AR if ar else DISCLAIMER,
    }

"""Rule-based symptom triage (ESI-style 1-5) with department routing.

Level 1 = resuscitation, 2 = emergent, 3 = urgent, 4 = less urgent, 5 = non-urgent.
This is decision *support* for front-desk and chatbot routing - a clinician
must confirm every triage decision.
"""
import re
from dataclasses import dataclass, field

DISCLAIMER = {
    "en": "Automated triage is decision support only and is not a diagnosis. "
          "A licensed clinician must review. In an emergency {emergency}.",
    "ar": "الفرز الآلي للمساعدة فقط وليس تشخيصاً طبياً. في حالات الطوارئ {emergency}.",
    "hi": "स्वचालित ट्राइएज केवल सहायता के लिए है, यह निदान नहीं है। डॉक्टर द्वारा जांच ज़रूरी है। आपात स्थिति में {emergency}।",
    "mr": "स्वयंचलित ट्रायज फक्त मदतीसाठी आहे, हे निदान नाही. डॉक्टरांनी तपासणे आवश्यक आहे. आपत्कालीन परिस्थितीत {emergency}.",
}
LEVEL_LABELS = {1: "Resuscitation", 2: "Emergent", 3: "Urgent", 4: "Less urgent", 5: "Non-urgent"}
LEVEL_LABELS_AR = {1: "إنعاش فوري", 2: "طارئ", 3: "عاجل", 4: "أقل إلحاحاً", 5: "غير عاجل"}
LEVEL_LABELS_HI = {1: "तुरंत जीवन रक्षा", 2: "आपातकालीन", 3: "अत्यावश्यक", 4: "कम अत्यावश्यक", 5: "सामान्य"}
LEVEL_LABELS_MR = {1: "तात्काळ जीवनरक्षण", 2: "आपत्कालीन", 3: "तातडीचे", 4: "कमी तातडीचे", 5: "सामान्य"}
# Cases a doctor in India must treat as medico-legal (police intimation): suggest the MLC flag
MLC_RULES = {"major trauma", "poisoning / bites", "suicidal thoughts"}


@dataclass
class Rule:
    name: str
    keywords: list
    level: int
    department: str
    red_flag: bool = False
    keywords_ar: list = field(default_factory=list)
    keywords_hi: list = field(default_factory=list)  # Hindi (Devanagari) and Hinglish (romanised Hindi)
    keywords_mr: list = field(default_factory=list)  # Marathi (Devanagari and romanised)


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
    Rule("poisoning / bites", ["poison", "poisoning", "overdose", "swallowed pills", "pesticide", "rat poison",
                               "snake bite", "snakebite", "bitten by a snake", "scorpion sting"], 2, "EM", True,
         ["تسمم", "جرعة زائدة", "لدغة ثعبان", "لدغة عقرب"]),
    Rule("major trauma", ["car accident", "road accident", "fell from height", "head injury", "severe burn", "burns",
                          "acid attack", "stab", "gunshot", "assault", "assaulted", "beaten up", "attacked"], 2, "EM", True,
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
    "en": {1: "{Emergency} now or go to the nearest Emergency Department immediately. Do not wait for an appointment.",
           2: "Go to the Emergency Department now. If symptoms worsen {emergency}.",
           3: "You should be seen today. We will offer the earliest same-day slot or urgent care.",
           4: "Book an appointment within 1-2 days. Seek urgent care if symptoms get worse.",
           5: "Book a routine appointment at a time that suits you."},
    "ar": {1: "{Emergency} فوراً أو توجه إلى أقرب قسم طوارئ. لا تنتظر موعداً.",
           2: "توجه إلى قسم الطوارئ الآن. إذا ساءت الأعراض {emergency}.",
           3: "يجب أن يتم فحصك اليوم. سنقترح أقرب موعد متاح اليوم.",
           4: "احجز موعداً خلال يوم أو يومين، وراجع الطوارئ إذا ساءت الأعراض.",
           5: "احجز موعداً روتينياً في الوقت المناسب لك."},
    "hi": {1: "तुरंत {emergency} या नज़दीकी इमरजेंसी विभाग जाएं। अपॉइंटमेंट का इंतज़ार न करें।",
           2: "अभी इमरजेंसी विभाग जाएं। लक्षण बढ़ें तो {emergency}।",
           3: "आपको आज ही दिखाना चाहिए। हम आज का सबसे जल्दी समय देंगे।",
           4: "1-2 दिन में अपॉइंटमेंट लें। लक्षण बढ़ें तो तुरंत डॉक्टर को दिखाएं।",
           5: "अपनी सुविधा के अनुसार सामान्य अपॉइंटमेंट लें।"},
    "mr": {1: "ताबडतोब {emergency} किंवा जवळच्या इमर्जन्सी विभागात जा. अपॉइंटमेंटची वाट पाहू नका.",
           2: "आत्ताच इमर्जन्सी विभागात जा. लक्षणे वाढल्यास {emergency}.",
           3: "तुम्हाला आजच दाखवायला हवे. आम्ही आजची सर्वात लवकरची वेळ देऊ.",
           4: "1-2 दिवसांत अपॉइंटमेंट घ्या. लक्षणे वाढल्यास लगेच डॉक्टरांना दाखवा.",
           5: "तुमच्या सोयीनुसार नेहमीची अपॉइंटमेंट घ्या."},
}

# Hindi in Devanagari and Hinglish (romanised Hindi, as most people type on WhatsApp)
HINDI_KEYWORDS = {
    "cardiac arrest / unresponsive": ["बेहोश", "सांस नहीं ले रहा", "behosh", "saans nahi le raha", "saans nahi le rahi"],
    "severe breathing difficulty": ["सांस लेने में तकलीफ", "दम घुट", "सांस नहीं आ रही", "saans lene mein takleef",
                                    "saans nahi aa rahi", "dum ghut"],
    "possible heart attack": ["सीने में दर्द", "छाती में दर्द", "दिल का दौरा", "seene mein dard", "sine me dard",
                              "chhati mein dard", "chati me dard", "dil ka daura", "heart attack"],
    "possible stroke": ["लकवा", "मुंह टेढ़ा", "बोलने में दिक्कत", "lakwa", "muh tedha", "bolne mein dikkat"],
    "severe bleeding": ["बहुत खून", "खून बह रहा", "खून की उल्टी", "bahut khoon", "khoon beh raha", "khoon ki ulti"],
    "anaphylaxis": ["गला सूज", "जीभ सूज", "gala sooj", "jeebh sooj"],
    "seizure": ["दौरा पड़", "मिर्गी", "झटके", "daura pad", "mirgi", "jhatke"],
    "major trauma": ["एक्सीडेंट", "सिर में चोट", "बुरी तरह जल", "मारपीट", "तेजाब", "accident ho gaya", "sir mein chot",
                     "jal gaya", "maar peet", "maarpeet", "marpit"],
    "poisoning / bites": ["ज़हर", "जहर", "कीटनाशक", "सांप ने काटा", "सांप काट", "बिच्छू", "zeher", "zehar", "jahar",
                          "saanp ne kaata", "saap ne kata", "saanp kaat", "bichhu", "keetnashak"],
    "suicidal thoughts": ["आत्महत्या", "मरना चाहता", "मरना चाहती", "aatmahatya", "marna chahta", "marna chahti",
                          "khud ko khatam"],
    "pregnancy emergency": ["प्रसव पीड़ा", "पानी की थैली फट", "गर्भवती और खून", "labour shuru", "pani ki thaili"],
    "high fever in infant": ["नवजात को बुखार", "छोटे बच्चे को तेज बुखार", "navjaat ko bukhar"],
    "high fever": ["तेज बुखार", "tez bukhar", "bahut tez bukhar"],
    "fracture": ["हड्डी टूट", "haddi toot", "haddi tut"],
    "dehydration": ["बहुत उल्टी", "बहुत दस्त", "bahut ulti", "bahut dast"],
    "fever / flu": ["बुखार", "खांसी", "जुकाम", "सर्दी", "गले में खराश", "bukhar", "bukhaar", "khansi", "khaansi",
                    "zukam", "jukam", "sardi", "gale mein kharash"],
    "stomach upset": ["पेट दर्द", "पेट में दर्द", "दस्त", "उल्टी", "जी मिचलाना", "एसिडिटी", "pet dard",
                      "pet mein dard", "dast", "loose motion", "ulti", "acidity", "gas ki problem"],
    "ear/nose/throat": ["कान में दर्द", "kaan mein dard", "kaan dard"],
    "musculoskeletal": ["कमर दर्द", "घुटने में दर्द", "जोड़ों में दर्द", "kamar dard", "ghutne mein dard",
                        "jodon mein dard", "gardan dard"],
    "urinary": ["पेशाब में जलन", "peshab mein jalan", "pesab me jalan"],
    "headache": ["सिर दर्द", "चक्कर", "sir dard", "sar dard", "chakkar"],
    "eye problem": ["आंख में दर्द", "आंख लाल", "aankh mein dard", "aankh lal"],
    "pregnancy care": ["गर्भवती", "प्रेग्नेंट", "pregnant hoon"],
    "child illness": ["मेरा बेटा", "मेरी बेटी", "मेरे बच्चे", "बच्चे को", "mera beta", "meri beti", "mere bachche",
                      "bachche ko", "bacche ko"],
    "mental health": ["तनाव", "नींद नहीं", "घबराहट", "tension", "neend nahi", "ghabrahat"],
    "heart follow-up": ["बीपी", "bp high", "bp ki dawai"],
    "skin": ["खुजली", "दाने", "khujli", "daane"],
    "dental": ["दांत", "daant", "dant dard"],
    "routine check": ["जांच", "शुगर", "checkup karwana", "sugar test", "jaanch"],
}

MARATHI_KEYWORDS = {
    "cardiac arrest / unresponsive": ["बेशुद्ध", "श्वास घेत नाही", "beshuddh", "shwas ghet nahi"],
    "severe breathing difficulty": ["श्वास घ्यायला त्रास", "दम लागतो", "धाप लागते", "shwas ghyayla tras", "dam lagto"],
    "possible heart attack": ["छातीत दुखत", "छातीत दुखणे", "छातीत कळ", "हृदयविकाराचा झटका", "chhatit dukhat",
                              "chatit dukhat"],
    "possible stroke": ["अर्धांगवायू", "तोंड वाकडे", "बोलायला त्रास", "ardhangvayu"],
    "severe bleeding": ["खूप रक्त", "रक्तस्त्राव", "रक्ताची उलटी", "khup rakta"],
    "seizure": ["फिट आली", "आकडी", "fit aali", "akdi"],
    "major trauma": ["अपघात", "डोक्याला मार", "भाजले", "भाजला", "मारहाण", "apghat", "dokyala mar", "bhajla", "marhan"],
    "poisoning / bites": ["विष प्यायले", "विष प्याला", "विषबाधा", "साप चावला", "विंचू चावला", "vish pyala", "sap chavla",
                          "saap chavla", "vinchu chavla"],
    "suicidal thoughts": ["जीव द्यायचा", "मरायचे आहे", "मरायचं आहे", "marayche aahe", "jeev dyaycha"],
    "pregnancy emergency": ["प्रसूती कळा", "गरोदर आणि रक्त", "pani gela"],
    "high fever": ["खूप ताप", "जास्त ताप", "khup tap", "jast tap"],
    "fracture": ["हाड मोडले", "हाड तुटले", "haad modla"],
    "dehydration": ["खूप उलट्या", "खूप जुलाब", "khup ultya", "khup julab"],
    "fever / flu": ["ताप", "खोकला", "सर्दी", "घसा दुखत", "taap", "tap aala", "tap aahe", "khokla"],
    "stomach upset": ["पोट दुखत", "पोटात दुखत", "जुलाब", "उलटी", "उलट्या", "pot dukhat", "potat dukhat", "julab"],
    "ear/nose/throat": ["कान दुखत", "kaan dukhat"],
    "musculoskeletal": ["कंबर दुखत", "गुडघे दुखत", "सांधे दुखत", "पाठ दुखत", "kambar dukhat", "gudghe dukhat"],
    "urinary": ["लघवीला जळजळ", "लघवी करताना जळजळ", "laghvila jaljal"],
    "headache": ["डोके दुखत", "डोकं दुखतंय", "डोकेदुखी", "doke dukhat", "dokedukhi"],
    "eye problem": ["डोळे दुखत", "डोळा लाल", "dola lal"],
    "pregnancy care": ["गरोदर", "garodar"],
    "child illness": ["माझा मुलगा", "माझी मुलगी", "बाळाला", "मुलाला", "majha mulga", "mazi mulgi", "balala"],
    "mental health": ["ताण", "झोप येत नाही", "zop yet nahi"],
    "skin": ["खाज", "पुरळ", "khaj"],
    "dental": ["दात", "दाढ दुखत", "daat dukhat"],
    "routine check": ["तपासणी", "tapasni"],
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


for _r in RULES:
    _r.keywords_hi = HINDI_KEYWORDS.get(_r.name, [])
    _r.keywords_mr = MARATHI_KEYWORDS.get(_r.name, [])


def _emergency(lang):
    from .. import market
    return market.current().text(market.current().emergency, lang)


def triage(text, age=None, pregnant=False, lang="en"):
    """Return a triage dict for free-text symptoms."""
    t = _norm(text)
    matches = []
    for rule in RULES:
        if any(_contains(t, kw) for kw in rule.keywords + rule.keywords_ar + rule.keywords_hi + rule.keywords_mr):
            matches.append(rule)

    temp = re.search(r"(3[89]|4[0-2])(?:[.,]\d)?\s*(?:°|c|degrees|درجة)", t)
    # India mostly measures fever in Fahrenheit: 102 F is about 39 C
    temp_f = re.search(r"\b(10[2-7])(?:[.,]\d)?\s*(?:°\s*f|f\b|degree|डिग्री)", t)

    if not matches:
        level, dept, primary = 5, "IM", None
    else:
        primary = min(matches, key=lambda r: r.level)
        level, dept = primary.level, primary.department

    # Modifiers
    if any(r.name == "child illness" for r in matches) and dept not in ("EM", "PSY", "OBG"):
        dept = "PED"  # "my son / my child ..." -> pediatrics unless it is an emergency
    if ((temp and float(temp.group(1)) >= 39) or temp_f) and level > 3:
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
    lang = lang if lang in ("en", "ar", "hi", "mr") else "en"
    em = _emergency(lang)
    labels = {"en": LEVEL_LABELS, "ar": LEVEL_LABELS_AR, "hi": LEVEL_LABELS_HI, "mr": LEVEL_LABELS_MR}[lang]
    mlc = [r.name for r in matches if r.name in MLC_RULES]
    return {
        "level": level,
        "label": labels[level],
        "department_code": dept,
        "emergency": level <= 2,
        "matched": [r.name for r in matches],
        "red_flags": red_flags,
        "advice": ADVICE[lang][level].format(emergency=em, Emergency=em[:1].upper() + em[1:]),
        "disclaimer": DISCLAIMER[lang].format(emergency=em),
        # India: accidents, assault, burns, poisoning and suicide attempts are medico-legal cases
        "mlc_suggested": bool(mlc), "mlc_reasons": mlc,
    }

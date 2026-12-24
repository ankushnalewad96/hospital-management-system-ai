"""AI Receptionist: bilingual (English / Arabic) conversational front desk.

Capabilities
  * Emergency detection on every message -> directs to the local emergency number / ER immediately
  * Symptom triage -> routes to the right department
  * Patient identification by Emirates ID, UAE mobile or MRN; quick registration
  * Books, lists and cancels appointments using the smart scheduler
  * Answers FAQs (hours, insurance, visiting, parking, prices...) via RAG
  * Hands over to a human when unsure

Conversation state is persisted per session id, so it works over web chat,
WhatsApp or kiosk front-ends alike.
"""
import json
import re
import uuid
from datetime import datetime

from flask import current_app

from .. import db, market, services
from ..auth import ApiError
from ..india import is_devanagari
from ..uae import is_arabic
from . import rag, scheduler
from .triage import triage

# {emergency}, {id_hint}, {id_label}, {bring}, {contact} and {facility} are filled from the market profile.
T = {
    "en": {
        "greet": "Hello! I'm the virtual receptionist at {facility}. I can book or cancel appointments, check your symptoms, "
                 "and answer questions about hours, insurance and visiting. How can I help?",
        "emergency": "⚠️ This sounds like an emergency ({flags}). Please {emergency} now or go to the nearest Emergency "
                     "Department. Our ER is open 24/7. Do not wait for an appointment.",
        "ask_id": "Sure. Please share {id_hint} so I can find your file.",
        "ask_id_wa": "I couldn't find a file linked to this WhatsApp number. Please send your {id_label} or MRN, "
                     "or reply with your full name to register as a new patient.",
        "not_found": "I couldn't find a file with that. To register you quickly, please tell me your full name (first and last).",
        "need_contact": "I still need a way to identify you: please send your {id_label} or mobile number.",
        "bad_name": "Please send your first and last name.",
        "registered": "Thanks {name}, you're registered (MRN {mrn}).",
        "found": "Welcome back, {name}.",
        "ask_reason": "What is the reason for your visit, or what symptoms do you have?",
        "triage": "Based on what you described, I'd suggest {dept} (priority: {label}). {advice}",
        "slots": "Here are the best available slots:\n{list}\nReply with the number to book, or 'more' for other options.",
        "no_slots": "Sorry, there are no free slots in the next few days for {dept}. I've flagged this for our team to call you back.",
        "pick_number": "Please reply with a number from the list (e.g. 1).",
        "booked": "✅ Booked! {doctor} ({dept}) on {when}. Please arrive 15 minutes early and bring {bring}. Reference: #{id}.",
        "no_upcoming": "You don't have any upcoming appointments.",
        "upcoming": "Your upcoming appointments:\n{list}",
        "cancel_pick": "Which appointment should I cancel?\n{list}\nReply with the number.",
        "cancelled": "Your appointment on {when} has been cancelled. Would you like to book another time?",
        "handoff": "I'm not completely sure about that. I've passed your question to our front-desk team, who will reply shortly. "
                   "You can also call us on {contact}.",
        "reset": "No problem, let's start again. How can I help?",
        "error": "Sorry, something went wrong: {msg}",
    },
    "ar": {
        "greet": "مرحباً! أنا موظف الاستقبال الافتراضي في {facility}. يمكنني حجز المواعيد أو إلغاؤها، وتقييم الأعراض، "
                 "والإجابة عن أسئلتك حول ساعات العمل والتأمين والزيارة. كيف يمكنني مساعدتك؟",
        "emergency": "⚠️ يبدو أن هذه حالة طارئة ({flags}). {emergency} فوراً أو توجه إلى أقرب قسم طوارئ. "
                     "قسم الطوارئ لدينا يعمل على مدار الساعة.",
        "ask_id": "بكل سرور. يرجى إرسال {id_hint}.",
        "ask_id_wa": "لم أجد ملفاً مرتبطاً برقم واتساب هذا. يرجى إرسال {id_label} أو رقم الملف الطبي، "
                     "أو اكتب اسمك الكامل للتسجيل كمريض جديد.",
        "not_found": "لم أجد ملفاً بهذه البيانات. لتسجيلك بسرعة، يرجى كتابة اسمك الكامل (الاسم الأول واسم العائلة).",
        "need_contact": "أحتاج إلى {id_label} أو رقم الهاتف المتحرك للتعرف عليك.",
        "bad_name": "يرجى كتابة الاسم الأول واسم العائلة.",
        "registered": "شكراً {name}، تم تسجيلك (رقم الملف {mrn}).",
        "found": "أهلاً بعودتك، {name}.",
        "ask_reason": "ما سبب الزيارة أو ما الأعراض التي تشعر بها؟",
        "triage": "بناءً على ما وصفته، أقترح قسم {dept} (الأولوية: {label}). {advice}",
        "slots": "هذه أفضل المواعيد المتاحة:\n{list}\nأرسل رقم الموعد للحجز.",
        "no_slots": "عذراً، لا توجد مواعيد متاحة في الأيام القادمة لقسم {dept}. سيتواصل معك فريقنا قريباً.",
        "pick_number": "يرجى إرسال رقم من القائمة (مثلاً 1).",
        "booked": "✅ تم الحجز! {doctor} ({dept}) بتاريخ {when}. يرجى الحضور قبل 15 دقيقة مع {bring}. المرجع: #{id}.",
        "no_upcoming": "لا توجد لديك مواعيد قادمة.",
        "upcoming": "مواعيدك القادمة:\n{list}",
        "cancel_pick": "أي موعد تريد إلغاءه؟\n{list}\nأرسل الرقم.",
        "cancelled": "تم إلغاء موعدك بتاريخ {when}. هل ترغب في حجز موعد آخر؟",
        "handoff": "لست متأكداً من الإجابة. تم تحويل سؤالك إلى فريق الاستقبال وسيرد عليك قريباً.",
        "reset": "لا مشكلة، لنبدأ من جديد. كيف يمكنني مساعدتك؟",
        "error": "عذراً، حدث خطأ: {msg}",
    },
    "hi": {
        "greet": "नमस्ते! मैं {facility} की वर्चुअल रिसेप्शनिस्ट हूं। मैं अपॉइंटमेंट बुक या कैंसिल कर सकती हूं, आपके लक्षण "
                 "देख सकती हूं, और समय, बीमा व मुलाकात से जुड़े सवालों के जवाब दे सकती हूं। मैं आपकी क्या मदद करूं?",
        "emergency": "⚠️ यह आपात स्थिति लगती है ({flags})। कृपया तुरंत {emergency} या नज़दीकी इमरजेंसी विभाग जाएं। "
                     "हमारी इमरजेंसी 24 घंटे खुली है। अपॉइंटमेंट का इंतज़ार न करें।",
        "ask_id": "ज़रूर। आपकी फ़ाइल ढूंढने के लिए कृपया {id_hint} भेजें।",
        "ask_id_wa": "इस WhatsApp नंबर से जुड़ी कोई फ़ाइल नहीं मिली। कृपया अपना {id_label} या MRN भेजें, "
                     "या नए मरीज़ के रूप में रजिस्टर करने के लिए अपना पूरा नाम लिखें।",
        "not_found": "इस जानकारी से कोई फ़ाइल नहीं मिली। जल्दी रजिस्ट्रेशन के लिए कृपया अपना पूरा नाम (पहला और आखिरी) लिखें।",
        "need_contact": "पहचान के लिए कृपया अपना {id_label} या मोबाइल नंबर भेजें।",
        "bad_name": "कृपया अपना पहला और आखिरी नाम लिखें।",
        "registered": "धन्यवाद {name}, आपका रजिस्ट्रेशन हो गया है (MRN {mrn})।",
        "found": "फिर से स्वागत है, {name}।",
        "ask_reason": "आप किस कारण से दिखाना चाहते हैं, या आपको क्या तकलीफ है?",
        "triage": "आपने जो बताया उसके आधार पर मेरा सुझाव है: {dept} (प्राथमिकता: {label})। {advice}",
        "slots": "ये सबसे अच्छे उपलब्ध समय हैं:\n{list}\nबुक करने के लिए नंबर भेजें, या दूसरे समय के लिए 'more' लिखें।",
        "no_slots": "माफ़ कीजिए, अगले कुछ दिनों में {dept} में कोई समय खाली नहीं है। हमारी टीम आपको कॉल करेगी।",
        "pick_number": "कृपया सूची में से एक नंबर भेजें (जैसे 1)।",
        "booked": "✅ बुक हो गया! {doctor} ({dept}), {when}। कृपया 15 मिनट पहले आएं और साथ लाएं: {bring}। संदर्भ: #{id}।",
        "no_upcoming": "आपकी कोई आने वाली अपॉइंटमेंट नहीं है।",
        "upcoming": "आपकी आने वाली अपॉइंटमेंट:\n{list}",
        "cancel_pick": "कौन सी अपॉइंटमेंट कैंसिल करूं?\n{list}\nनंबर भेजें।",
        "cancelled": "{when} की आपकी अपॉइंटमेंट कैंसिल कर दी गई है। क्या आप कोई दूसरा समय बुक करना चाहेंगे?",
        "handoff": "मुझे इसका पक्का जवाब नहीं पता। मैंने आपका सवाल हमारी रिसेप्शन टीम को भेज दिया है, वे जल्दी जवाब देंगे। "
                   "आप हमें {contact} पर कॉल भी कर सकते हैं।",
        "reset": "कोई बात नहीं, फिर से शुरू करते हैं। मैं क्या मदद करूं?",
        "error": "माफ़ कीजिए, कुछ गड़बड़ हो गई: {msg}",
    },
    "mr": {
        "greet": "नमस्कार! मी {facility} ची व्हर्च्युअल रिसेप्शनिस्ट आहे. मी अपॉइंटमेंट बुक किंवा रद्द करू शकते, तुमची लक्षणे "
                 "पाहू शकते, आणि वेळा, विमा व भेटीच्या प्रश्नांची उत्तरे देऊ शकते. मी तुम्हाला कशी मदत करू?",
        "emergency": "⚠️ ही आपत्कालीन परिस्थिती वाटते ({flags}). कृपया ताबडतोब {emergency} किंवा जवळच्या इमर्जन्सी विभागात जा. "
                     "आमची इमर्जन्सी 24 तास सुरू असते. अपॉइंटमेंटची वाट पाहू नका.",
        "ask_id": "नक्की. तुमची फाइल शोधण्यासाठी कृपया {id_hint} पाठवा.",
        "ask_id_wa": "या WhatsApp नंबरशी जोडलेली फाइल सापडली नाही. कृपया तुमचा {id_label} किंवा MRN पाठवा, "
                     "किंवा नवीन रुग्ण म्हणून नोंदणीसाठी तुमचे पूर्ण नाव लिहा.",
        "not_found": "या माहितीने कोणतीही फाइल सापडली नाही. झटपट नोंदणीसाठी कृपया तुमचे पूर्ण नाव (नाव आणि आडनाव) लिहा.",
        "need_contact": "ओळखीसाठी कृपया तुमचा {id_label} किंवा मोबाइल नंबर पाठवा.",
        "bad_name": "कृपया तुमचे नाव आणि आडनाव लिहा.",
        "registered": "धन्यवाद {name}, तुमची नोंदणी झाली आहे (MRN {mrn}).",
        "found": "पुन्हा स्वागत आहे, {name}.",
        "ask_reason": "तुम्हाला कोणत्या कारणासाठी दाखवायचे आहे, किंवा काय त्रास होत आहे?",
        "triage": "तुम्ही सांगितलेल्या माहितीनुसार माझी सूचना: {dept} (प्राधान्य: {label}). {advice}",
        "slots": "या सर्वात चांगल्या उपलब्ध वेळा आहेत:\n{list}\nबुक करण्यासाठी क्रमांक पाठवा, किंवा इतर वेळांसाठी 'more' लिहा.",
        "no_slots": "माफ करा, पुढील काही दिवसांत {dept} मध्ये वेळ उपलब्ध नाही. आमची टीम तुम्हाला कॉल करेल.",
        "pick_number": "कृपया यादीतील एक क्रमांक पाठवा (उदा. 1).",
        "booked": "✅ बुक झाले! {doctor} ({dept}), {when}. कृपया 15 मिनिटे आधी या आणि सोबत आणा: {bring}. संदर्भ: #{id}.",
        "no_upcoming": "तुमची कोणतीही आगामी अपॉइंटमेंट नाही.",
        "upcoming": "तुमच्या आगामी अपॉइंटमेंट:\n{list}",
        "cancel_pick": "कोणती अपॉइंटमेंट रद्द करू?\n{list}\nक्रमांक पाठवा.",
        "cancelled": "{when} ची तुमची अपॉइंटमेंट रद्द केली आहे. तुम्हाला दुसरी वेळ बुक करायची आहे का?",
        "handoff": "मला याचे नक्की उत्तर माहीत नाही. मी तुमचा प्रश्न आमच्या रिसेप्शन टीमकडे पाठवला आहे, ते लवकरच उत्तर देतील. "
                   "तुम्ही आम्हाला {contact} वर कॉलही करू शकता.",
        "reset": "काही हरकत नाही, पुन्हा सुरुवात करूया. मी कशी मदत करू?",
        "error": "माफ करा, काहीतरी चूक झाली: {msg}",
    },
}

INTENTS = {
    "reset": ["start over", "restart", "reset", "cancel that", "never mind", "nevermind", "ابدأ من جديد", "إعادة",
              "फिर से शुरू", "dobara shuru", "पुन्हा सुरू"],
    "greet": ["hello", "hi", "hey", "good morning", "good evening", "salam", "marhaba", "مرحبا", "السلام عليكم", "اهلا", "أهلا",
              "namaste", "namaskar", "नमस्ते", "नमस्कार", "राम राम"],
    "cancel": ["cancel my appointment", "cancel appointment", "cancel booking", "cancel", "الغاء", "إلغاء", "الغي", "ألغي",
               "रद्द", "कैंसिल", "रद्द करा"],
    "my_appts": ["my appointment", "my appointments", "when is my", "upcoming appointment", "check my booking", "موعدي", "مواعيدي",
                 "meri appointment", "मेरी अपॉइंटमेंट", "माझी अपॉइंटमेंट", "mazi appointment"],
    "book": ["book", "appointment", "see a doctor", "see doctor", "schedule", "consultation", "reserve",
             "حجز", "احجز", "موعد", "أريد طبيب", "اريد طبيب",
             "अपॉइंटमेंट", "डॉक्टर से मिलना", "दिखाना है", "बुक", "doctor ko dikhana", "dikhana hai",
             "दाखवायचे", "डॉक्टरांना भेटायचे", "dakhvayche", "appointment pahije"],
    "human": ["human", "agent", "real person", "talk to someone", "speak to someone", "operator", "موظف", "شخص حقيقي",
              "इंसान से बात", "स्टाफ से बात", "kisi insaan se baat", "staff se baat", "माणसाशी बोलायचे"],
}

ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩०१२३४५६७८९", "01234567890123456789")  # Arabic + Devanagari digits
EID_RE = re.compile(r"784[-\s]?\d{4}[-\s]?\d{7}[-\s]?\d")
PHONE_RE = re.compile(r"(?:\+?971|00971|0)?\s?5\d[\s-]?\d{3}[\s-]?\d{4}")
ABHA_RE = re.compile(r"(?<!\d)\d{2}[-\s]?\d{4}[-\s]?\d{4}[-\s]?\d{4}(?!\d)")
PHONE_IN_RE = re.compile(r"(?<!\d)(?:\+?91[\s-]?|0)?[6-9]\d{4}[\s-]?\d{5}(?!\d)")
ID_RES = {"AE": (EID_RE, PHONE_RE), "IN": (ABHA_RE, PHONE_IN_RE)}
MRN_RE = re.compile(r"\bMRN\d{6,}\b", re.I)


MARATHI_MARKERS = ("आहे", "आहेत", "मला", "माझा", "माझी", "माझे", "तुम्ही", "करायची", "करायचे", "पाहिजे", "हवी", "हवा",
                   "झाला", "झाली", "नाही", "दुखत", "कधी", "किती", "कुठे", "आणि", "का?", "आम्ही")
HINDI_MARKERS = ("है", "हैं", "मुझे", "मेरा", "मेरी", "मेरे", "नहीं", "आप", "करना", "चाहिए", "हूं", "हूँ", "कब", "कितना",
                 "कहाँ", "कहां", "और", "क्या", "हम")


def hindi_or_marathi(text):
    """Both use Devanagari; tell them apart by common function words (नाही vs नहीं, आहे vs है, मला vs मुझे)."""
    words = re.findall(r"[\u0900-\u097F]+\??", text)
    mr = sum(1 for w in words if w in MARATHI_MARKERS or w.rstrip("?") in MARATHI_MARKERS)
    hi = sum(1 for w in words if w in HINDI_MARKERS or w.rstrip("?") in HINDI_MARKERS)
    if mr == hi:
        return None  # can't tell (e.g. just "नमस्कार"); caller keeps the conversation's language
    return "mr" if mr > hi else "hi"


def _has(text, phrases):
    t = text.lower()
    for p in phrases:
        if re.search(r"[a-z]", p):
            if re.search(r"(?<![a-z])" + re.escape(p) + r"(?![a-z])", t):
                return True
        elif p in t:
            return True
    return False


def detect_intent(text):
    for intent in ("reset", "human", "cancel", "my_appts", "book", "greet"):
        if _has(text, INTENTS[intent]):
            # "cancel" alone inside a booking sentence ("book, cancel later") is rare; keep order simple
            return intent
    return None


def _fmt_when(iso, lang):
    dt = datetime.fromisoformat(iso)
    return dt.strftime("%a %d %b %Y, %H:%M") if lang == "en" else dt.strftime("%d/%m/%Y %H:%M")


def _id_res():
    return ID_RES[market.current().code]


def _dept_name(code, lang):
    row = db.query("SELECT name_en, name_ar, name_hi FROM departments WHERE code = ?", (code,), one=True)
    if not row:
        return code
    return {"ar": row["name_ar"], "hi": row["name_hi"], "mr": row["name_hi"]}.get(lang) or row["name_en"]


class Receptionist:
    def __init__(self, session_id=None, channel="web", phone=None):
        """channel: web | whatsapp | kiosk. `phone` is the verified sender number (WhatsApp)."""
        self.session_id = session_id or uuid.uuid4().hex
        self.channel, self.phone = channel, phone
        row = db.query("SELECT * FROM chat_sessions WHERE id = ?", (self.session_id,), one=True)
        if row:
            self.state = json.loads(row["state"])
            self.lang = row["language"] or "en"
        else:
            self.state, self.lang = {}, current_app.config["DEFAULT_LANGUAGE"]
            db.insert("chat_sessions", {"id": self.session_id, "state": "{}", "language": self.lang, "channel": channel})
        if phone and not self.state.get("patient_id"):
            # WhatsApp numbers are verified by Meta, so a match identifies the patient
            p = services.find_patient(phone=phone)
            if p:
                self.state["patient_id"] = p["id"]
                if not row:
                    self.lang = p.get("preferred_language") or self.lang

    # ---------------------------------------------------------------- helpers
    def t(self, key, **kw):
        m = market.current()
        kw.setdefault("facility", current_app.config["FACILITY_NAME"])
        for k in ("emergency", "id_hint", "id_label", "bring"):
            kw.setdefault(k, m.text(getattr(m, k), self.lang))
        kw.setdefault("contact", m.contact)
        return T.get(self.lang, T["en"])[key].format(**kw)

    def _save(self, needs_human=None):
        db.execute("UPDATE chat_sessions SET state = ?, language = ?, patient_id = ?, updated_at = datetime('now'), "
                   "needs_human = COALESCE(?, needs_human) WHERE id = ?",
                   (json.dumps(self.state), self.lang, self.state.get("patient_id"), needs_human, self.session_id))

    def _log(self, sender, msg, intent=None):
        db.insert("chat_messages", {"session_id": self.session_id, "sender": sender, "message": msg, "intent": intent})
        if sender == "user":
            db.execute("UPDATE chat_sessions SET last_user_message_at = datetime('now') WHERE id = ?", (self.session_id,))

    def _reply(self, text, intent, **extra):
        self._save(needs_human=1 if extra.get("handoff") else None)
        self._log("bot", text, intent)
        return {"session_id": self.session_id, "reply": text, "intent": intent, "language": self.lang,
                "state": {k: v for k, v in self.state.items() if k in ("flow", "step")}, **extra}

    def _reset_flow(self):
        pid = self.state.get("patient_id")
        self.state = {"patient_id": pid} if pid else {}

    # ---------------------------------------------------------------- main entry
    def handle(self, text):
        text = (text or "").strip()
        if not text:
            return self._reply(self.t("greet"), "greet")
        if is_arabic(text):
            self.lang = "ar"
        elif is_devanagari(text):
            guess = hindi_or_marathi(text) if "mr" in market.current().languages else "hi"
            self.lang = guess or (self.lang if self.lang in ("hi", "mr") else "hi")
        elif re.search(r"[a-zA-Z]{3,}", text):
            self.lang = "en"
        self._log("user", text)
        norm = text.translate(ARABIC_DIGITS)

        # 1. Safety first: emergency screening on every message
        tri = triage(norm, lang=self.lang)
        if tri["emergency"]:
            self._reset_flow()
            return self._reply(self.t("emergency", flags=", ".join(tri["red_flags"]) or tri["label"]),
                               "emergency", triage=tri)

        intent = detect_intent(norm)
        if intent == "reset":
            self._reset_flow()
            return self._reply(self.t("reset"), "reset")
        if intent == "human":
            self._reset_flow()
            return self._reply(self.t("handoff"), "handoff", handoff=True)

        # 2. Continue an active flow (unless the user explicitly switches to cancel / list)
        flow = self.state.get("flow")
        switching = intent in ("cancel", "my_appts") and {"cancel": "cancel", "my_appts": "list"}[intent] != flow
        if flow and not switching:
            return self._continue(norm, tri)
        if switching:
            self._reset_flow()

        # 3. New intent
        if intent == "greet" and self._only_greeting(norm):
            return self._reply(self.t("greet"), "greet")
        if intent in ("book", "cancel", "my_appts"):
            flow = {"book": "book", "cancel": "cancel", "my_appts": "list"}[intent]
            self.state.update({"flow": flow, "step": "identify"})
            if tri["matched"] and flow == "book":
                self.state["reason"] = text
                self.state["triage"] = tri
            return self._identify_or_continue(norm, flow)
        if tri["matched"]:
            self.state.update({"flow": "book", "step": "identify", "reason": text, "triage": tri})
            msg = self.t("triage", dept=_dept_name(tri["department_code"], self.lang), label=tri["label"], advice=tri["advice"])
            if self.state.get("patient_id"):
                return self._offer_slots(prefix=msg + "\n\n")
            return self._reply(msg + "\n\n" + self.t("ask_id"), "triage", triage=tri)

        # 4. Knowledge base (RAG)
        res = rag.answer(norm, market.knowledge_dir())
        if res["answer"] and res["confidence"] >= 0.25:
            return self._reply(res["answer"], "faq", sources=res["sources"], confidence=res["confidence"])
        return self._reply(self.t("handoff"), "handoff", handoff=True)

    # ---------------------------------------------------------------- flows
    def _identify_or_continue(self, text, flow):
        if self.state.get("patient_id"):
            return self._after_identified(flow, prefix="")
        found = self._try_identify(text)
        if found:
            return found
        return self._reply(self.t("ask_id_wa" if self.phone else "ask_id"), flow)

    @staticmethod
    def _only_greeting(text):
        """True for 'hi', 'good morning, how are you?'; False for 'hi, is there parking?'."""
        rest = text.lower()
        for p in sorted(INTENTS["greet"], key=len, reverse=True):
            rest = rest.replace(p, " ")
        return not rag.tokenize(rest)

    @staticmethod
    def _looks_like_name(text):
        words = [w for w in re.split(r"\s+", text.strip()) if w]
        return 2 <= len(words) <= 5 and all(re.fullmatch(r"[A-Za-zء-ي'.-]+", w) for w in words) \
            and not detect_intent(text)

    def _try_identify(self, text):
        c = self._try_extract_contact(text)
        mrn = MRN_RE.search(text)
        id_v, phone_v = c["national_id"], c["phone"]
        if not (id_v or phone_v or mrn):
            return None
        p = services.find_patient(national_id=id_v, phone=phone_v, mrn=mrn.group(0) if mrn else None)
        if p:
            self.state["patient_id"] = p["id"]
            return self._after_identified(self.state.get("flow"), prefix=self.t("found", name=p["first_name"]) + " ")
        self.state.update({"step": "register_name", "reg": {"national_id": id_v, "phone": phone_v}})
        return self._reply(self.t("not_found"), "register")

    def _after_identified(self, flow, prefix):
        if flow == "book":
            if self.state.get("reason"):
                tri = self.state.get("triage")
                if tri:
                    prefix += self.t("triage", dept=_dept_name(tri["department_code"], self.lang), label=tri["label"],
                                     advice=tri["advice"]) + "\n\n"
                return self._offer_slots(prefix=prefix)
            self.state["step"] = "reason"
            return self._reply(prefix + self.t("ask_reason"), "book")
        upcoming = db.query(
            "SELECT a.id, a.start_time, s.full_name AS doctor FROM appointments a JOIN staff s ON s.id = a.doctor_id "
            "WHERE a.patient_id = ? AND a.status = 'booked' AND a.start_time >= ? ORDER BY a.start_time",
            (self.state["patient_id"], datetime.now().isoformat(timespec="minutes")))
        if not upcoming:
            self._reset_flow()
            return self._reply(prefix + self.t("no_upcoming"), flow)
        listing = "\n".join(f"{i}. {_fmt_when(a['start_time'], self.lang)} — {a['doctor']}" for i, a in enumerate(upcoming, 1))
        if flow == "list":
            self._reset_flow()
            return self._reply(prefix + self.t("upcoming", list=listing), "my_appts", appointments=upcoming)
        self.state.update({"step": "choose_cancel", "options": [a["id"] for a in upcoming]})
        return self._reply(prefix + self.t("cancel_pick", list=listing), "cancel", appointments=upcoming)

    def _continue(self, text, tri):
        step = self.state.get("step")
        flow = self.state.get("flow")
        try:
            if step == "identify":
                found = self._try_identify(text)
                if found:
                    return found
                if self.phone and self._looks_like_name(text):
                    self.state["reg"] = {"phone": self.phone}
                    return self._register(text)
                return self._reply(self.t("ask_id_wa" if self.phone else "ask_id"), flow)
            if step == "register_name":
                return self._register(text)
            if step == "reason":
                self.state["reason"] = text
                self.state["triage"] = tri
                msg = self.t("triage", dept=_dept_name(tri["department_code"], self.lang), label=tri["label"], advice=tri["advice"])
                return self._offer_slots(prefix=msg + "\n\n")
            if step == "choose_slot":
                if _has(text, ["more", "other", "المزيد", "غير", "और", "दूसरा समय"]):
                    return self._offer_slots(offset=len(self.state.get("options", [])) + self.state.get("offset", 0))
                return self._choose_slot(text)
            if step == "choose_cancel":
                return self._choose_cancel(text)
        except ApiError as e:
            return self._reply(self.t("error", msg=e.message), "error")
        self._reset_flow()
        return self.handle(text)

    def _register(self, text):
        reg = self.state.get("reg") or {}
        idm = self._try_extract_contact(text)
        reg.update({k: v for k, v in idm.items() if v})
        if self.phone and not reg.get("phone"):
            reg["phone"] = self.phone
        id_re, phone_re = _id_res()
        name = phone_re.sub("", id_re.sub("", text)).strip(" ,.-।")
        name = re.sub(r"(?i)^(my name is|i am|i'm|name:|اسمي|انا|मेरा नाम|mera naam)\s*", "", name).strip()
        name = re.sub(r"\s+(है|hai)$", "", name).strip()
        parts = [p for p in re.split(r"\s+", name) if p and not re.search(r"\d", p)]
        if len(parts) < 2 and reg.get("pending_name"):
            name = reg["pending_name"]
            parts = name.split()
        if len(parts) < 2:
            self.state["reg"] = reg
            return self._reply(self.t("bad_name"), "register")
        if not reg.get("national_id") and not reg.get("phone"):
            self.state["reg"] = {**reg, "pending_name": name}
            return self._reply(self.t("need_contact"), "register")
        data = {"first_name": parts[0], "last_name": " ".join(parts[1:]),
                "preferred_language": self.lang, market.current().id_field: reg.get("national_id"), "phone": reg.get("phone")}
        if is_arabic(name):
            data["full_name_ar"] = name
        p = services.register_patient({k: v for k, v in data.items() if v})
        self.state["patient_id"] = p["id"]
        self.state.pop("reg", None)
        return self._after_identified(self.state.get("flow", "book"),
                                      prefix=self.t("registered", name=p["first_name"], mrn=p["mrn"]) + " ")

    @staticmethod
    def _try_extract_contact(text):
        m = market.current()
        id_re, phone_re = _id_res()
        nid = id_re.search(text)
        phone = phone_re.search(id_re.sub(" ", text))
        # Drop IDs that fail validation so a typo never gets stored on a new file
        return {"national_id": m.normalize_id(nid.group(0)) if nid else None,
                "phone": m.normalize_phone(phone.group(0)) if phone else None}

    def _offer_slots(self, prefix="", offset=0):
        tri = self.state.get("triage") or triage(self.state.get("reason", ""), lang=self.lang)
        dept = tri["department_code"]
        patient = db.query("SELECT * FROM patients WHERE id = ?", (self.state["patient_id"],), one=True)
        age = services.age_of(patient.get("dob")) if patient else None
        if age is not None and age < 14 and dept in ("IM", "GI", "ENT", "DERM"):
            dept = "PED"
        slots = scheduler.find_slots(department_code=dept, language=self.lang, urgency_level=tri["level"], limit=offset + 3)
        if not slots and dept != "IM":
            slots = scheduler.find_slots(department_code="IM", language=self.lang, urgency_level=tri["level"], limit=offset + 3)
        slots = slots[offset:offset + 3] or slots[:3]
        if not slots:
            self._reset_flow()
            return self._reply(prefix + self.t("no_slots", dept=_dept_name(dept, self.lang)), "no_slots", handoff=True)
        self.state.update({"step": "choose_slot", "options": slots, "offset": offset})
        listing = "\n".join(
            f"{i}. {_fmt_when(s['start_time'], self.lang)} — {s['doctor_name']} ({_dept_name(s['department_code'], self.lang)})"
            for i, s in enumerate(slots, 1))
        return self._reply(prefix + self.t("slots", list=listing), "offer_slots", slots=slots)

    @staticmethod
    def _pick(text, n):
        m = re.search(r"\b(\d{1,2})\b", text)
        if m and 1 <= int(m.group(1)) <= n:
            return int(m.group(1)) - 1
        words = {"first": 0, "second": 1, "third": 2, "الأول": 0, "الاول": 0, "الثاني": 1, "الثالث": 2,
                 "पहला": 0, "दूसरा": 1, "तीसरा": 2, "pehla": 0, "doosra": 1, "teesra": 2}
        for w, i in words.items():
            if w in text.lower() and i < n:
                return i
        return None

    def _choose_slot(self, text):
        opts = self.state.get("options", [])
        idx = self._pick(text, len(opts))
        if idx is None:
            return self._reply(self.t("pick_number"), "offer_slots")
        s = opts[idx]
        tri = self.state.get("triage") or {}
        appt = services.book_appointment(self.state["patient_id"], s["doctor_id"], s["start_time"],
                                         reason=self.state.get("reason"), source="ai_receptionist",
                                         triage_level=tri.get("level"))
        self._reset_flow()
        return self._reply(self.t("booked", doctor=appt["doctor_name"], dept=_dept_name(s["department_code"], self.lang),
                                  when=_fmt_when(appt["start_time"], self.lang), id=appt["id"]),
                           "booked", appointment=appt)

    def _choose_cancel(self, text):
        opts = self.state.get("options", [])
        idx = self._pick(text, len(opts))
        if idx is None:
            return self._reply(self.t("pick_number"), "cancel")
        appt = services.set_appointment_status(opts[idx], "cancelled")
        self._reset_flow()
        return self._reply(self.t("cancelled", when=_fmt_when(appt["start_time"], self.lang)), "cancelled", appointment=appt)

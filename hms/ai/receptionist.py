"""AI Receptionist: bilingual (English / Arabic) conversational front desk.

Capabilities
  * Emergency detection on every message -> directs to 998 / ER immediately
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

from .. import db, services
from ..auth import ApiError
from ..uae import is_arabic, normalize_emirates_id, normalize_uae_phone
from . import rag, scheduler
from .triage import triage

T = {
    "en": {
        "greet": "Hello! I'm the virtual receptionist at {facility}. I can book or cancel appointments, check your symptoms, "
                 "and answer questions about hours, insurance and visiting. How can I help?",
        "emergency": "⚠️ This sounds like an emergency ({flags}). Please call 998 now or go to the nearest Emergency "
                     "Department. Our ER is open 24/7. Do not wait for an appointment.",
        "ask_id": "Sure. Please share your Emirates ID (784-XXXX-XXXXXXX-X), UAE mobile number, or MRN so I can find your file.",
        "ask_id_wa": "I couldn't find a file linked to this WhatsApp number. Please send your Emirates ID or MRN, "
                     "or reply with your full name to register as a new patient.",
        "not_found": "I couldn't find a file with that. To register you quickly, please tell me your full name (first and last).",
        "need_contact": "I still need a way to identify you: please send your Emirates ID or UAE mobile number.",
        "bad_name": "Please send your first and last name.",
        "registered": "Thanks {name}, you're registered (MRN {mrn}).",
        "found": "Welcome back, {name}.",
        "ask_reason": "What is the reason for your visit, or what symptoms do you have?",
        "triage": "Based on what you described, I'd suggest {dept} (priority: {label}). {advice}",
        "slots": "Here are the best available slots:\n{list}\nReply with the number to book, or 'more' for other options.",
        "no_slots": "Sorry, there are no free slots in the next few days for {dept}. I've flagged this for our team to call you back.",
        "pick_number": "Please reply with a number from the list (e.g. 1).",
        "booked": "✅ Booked! {doctor} ({dept}) on {when}. Please arrive 15 minutes early and bring your Emirates ID and insurance card. Reference: #{id}.",
        "no_upcoming": "You don't have any upcoming appointments.",
        "upcoming": "Your upcoming appointments:\n{list}",
        "cancel_pick": "Which appointment should I cancel?\n{list}\nReply with the number.",
        "cancelled": "Your appointment on {when} has been cancelled. Would you like to book another time?",
        "handoff": "I'm not completely sure about that. I've passed your question to our front-desk team, who will reply shortly. "
                   "You can also call us on 800-HOSPITAL.",
        "reset": "No problem, let's start again. How can I help?",
        "error": "Sorry, something went wrong: {msg}",
    },
    "ar": {
        "greet": "مرحباً! أنا موظف الاستقبال الافتراضي في {facility}. يمكنني حجز المواعيد أو إلغاؤها، وتقييم الأعراض، "
                 "والإجابة عن أسئلتك حول ساعات العمل والتأمين والزيارة. كيف يمكنني مساعدتك؟",
        "emergency": "⚠️ يبدو أن هذه حالة طارئة ({flags}). يرجى الاتصال بالرقم 998 فوراً أو التوجه إلى أقرب قسم طوارئ. "
                     "قسم الطوارئ لدينا يعمل على مدار الساعة.",
        "ask_id": "بكل سرور. يرجى إرسال رقم الهوية الإماراتية أو رقم الهاتف المتحرك أو رقم الملف الطبي.",
        "ask_id_wa": "لم أجد ملفاً مرتبطاً برقم واتساب هذا. يرجى إرسال رقم الهوية الإماراتية أو رقم الملف الطبي، "
                     "أو اكتب اسمك الكامل للتسجيل كمريض جديد.",
        "not_found": "لم أجد ملفاً بهذه البيانات. لتسجيلك بسرعة، يرجى كتابة اسمك الكامل (الاسم الأول واسم العائلة).",
        "need_contact": "أحتاج إلى رقم الهوية الإماراتية أو رقم الهاتف المتحرك للتعرف عليك.",
        "bad_name": "يرجى كتابة الاسم الأول واسم العائلة.",
        "registered": "شكراً {name}، تم تسجيلك (رقم الملف {mrn}).",
        "found": "أهلاً بعودتك، {name}.",
        "ask_reason": "ما سبب الزيارة أو ما الأعراض التي تشعر بها؟",
        "triage": "بناءً على ما وصفته، أقترح قسم {dept} (الأولوية: {label}). {advice}",
        "slots": "هذه أفضل المواعيد المتاحة:\n{list}\nأرسل رقم الموعد للحجز.",
        "no_slots": "عذراً، لا توجد مواعيد متاحة في الأيام القادمة لقسم {dept}. سيتواصل معك فريقنا قريباً.",
        "pick_number": "يرجى إرسال رقم من القائمة (مثلاً 1).",
        "booked": "✅ تم الحجز! {doctor} ({dept}) بتاريخ {when}. يرجى الحضور قبل 15 دقيقة مع الهوية الإماراتية وبطاقة التأمين. المرجع: #{id}.",
        "no_upcoming": "لا توجد لديك مواعيد قادمة.",
        "upcoming": "مواعيدك القادمة:\n{list}",
        "cancel_pick": "أي موعد تريد إلغاءه؟\n{list}\nأرسل الرقم.",
        "cancelled": "تم إلغاء موعدك بتاريخ {when}. هل ترغب في حجز موعد آخر؟",
        "handoff": "لست متأكداً من الإجابة. تم تحويل سؤالك إلى فريق الاستقبال وسيرد عليك قريباً.",
        "reset": "لا مشكلة، لنبدأ من جديد. كيف يمكنني مساعدتك؟",
        "error": "عذراً، حدث خطأ: {msg}",
    },
}

INTENTS = {
    "reset": ["start over", "restart", "reset", "cancel that", "never mind", "nevermind", "ابدأ من جديد", "إعادة"],
    "greet": ["hello", "hi", "hey", "good morning", "good evening", "salam", "marhaba", "مرحبا", "السلام عليكم", "اهلا", "أهلا"],
    "cancel": ["cancel my appointment", "cancel appointment", "cancel booking", "cancel", "الغاء", "إلغاء", "الغي", "ألغي"],
    "my_appts": ["my appointment", "my appointments", "when is my", "upcoming appointment", "check my booking", "موعدي", "مواعيدي"],
    "book": ["book", "appointment", "see a doctor", "see doctor", "schedule", "consultation", "reserve",
             "حجز", "احجز", "موعد", "أريد طبيب", "اريد طبيب"],
    "human": ["human", "agent", "real person", "talk to someone", "speak to someone", "operator", "موظف", "شخص حقيقي"],
}

ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
EID_RE = re.compile(r"784[-\s]?\d{4}[-\s]?\d{7}[-\s]?\d")
PHONE_RE = re.compile(r"(?:\+?971|00971|0)?\s?5\d[\s-]?\d{3}[\s-]?\d{4}")
MRN_RE = re.compile(r"\bMRN\d{6,}\b", re.I)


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


def _dept_name(code, lang):
    row = db.query("SELECT name_en, name_ar FROM departments WHERE code = ?", (code,), one=True)
    if not row:
        return code
    return row["name_ar"] if lang == "ar" else row["name_en"]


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
        kw.setdefault("facility", current_app.config["FACILITY_NAME"])
        return T[self.lang][key].format(**kw)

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
        res = rag.answer(norm, current_app.config["KNOWLEDGE_DIR"])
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
        eid_v, phone_v = c["emirates_id"], c["phone"]
        if not (eid_v or phone_v or mrn):
            return None
        p = services.find_patient(emirates_id=eid_v, phone=phone_v, mrn=mrn.group(0) if mrn else None)
        if p:
            self.state["patient_id"] = p["id"]
            return self._after_identified(self.state.get("flow"), prefix=self.t("found", name=p["first_name"]) + " ")
        self.state.update({"step": "register_name", "reg": {"emirates_id": eid_v, "phone": phone_v}})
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
                if _has(text, ["more", "other", "المزيد", "غير"]):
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
        name = PHONE_RE.sub("", EID_RE.sub("", text)).strip(" ,.-")
        name = re.sub(r"(?i)^(my name is|i am|i'm|name:|اسمي|انا)\s*", "", name).strip()
        parts = [p for p in re.split(r"\s+", name) if p and not re.search(r"\d", p)]
        if len(parts) < 2 and reg.get("pending_name"):
            name = reg["pending_name"]
            parts = name.split()
        if len(parts) < 2:
            self.state["reg"] = reg
            return self._reply(self.t("bad_name"), "register")
        if not reg.get("emirates_id") and not reg.get("phone"):
            self.state["reg"] = {**reg, "pending_name": name}
            return self._reply(self.t("need_contact"), "register")
        data = {"first_name": parts[0], "last_name": " ".join(parts[1:]),
                "preferred_language": self.lang, "emirates_id": reg.get("emirates_id"), "phone": reg.get("phone")}
        if is_arabic(name):
            data["full_name_ar"] = name
        p = services.register_patient({k: v for k, v in data.items() if v})
        self.state["patient_id"] = p["id"]
        self.state.pop("reg", None)
        return self._after_identified(self.state.get("flow", "book"),
                                      prefix=self.t("registered", name=p["first_name"], mrn=p["mrn"]) + " ")

    @staticmethod
    def _try_extract_contact(text):
        eid = EID_RE.search(text)
        phone = PHONE_RE.search(EID_RE.sub(" ", text))
        # Drop IDs that fail the checksum so a typo never gets stored on a new file
        return {"emirates_id": normalize_emirates_id(eid.group(0)) if eid else None,
                "phone": normalize_uae_phone(phone.group(0)) if phone else None}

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
        words = {"first": 0, "second": 1, "third": 2, "الأول": 0, "الاول": 0, "الثاني": 1, "الثالث": 2}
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

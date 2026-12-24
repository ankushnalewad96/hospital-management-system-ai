"""WhatsApp Business (Meta Cloud API) channel for the AI receptionist.

Inbound:  Meta -> POST /webhooks/whatsapp  (signed with X-Hub-Signature-256)
          -> AI receptionist (session per WhatsApp number) -> reply via Graph API
Outbound: free-form replies inside the 24-hour customer-service window;
          appointment reminders use a pre-approved message template.

Setup (Meta App Dashboard -> WhatsApp -> Configuration):
  Callback URL  https://<your-domain>/webhooks/whatsapp
  Verify token  = HMS_WHATSAPP_VERIFY_TOKEN
  Subscribe to the `messages` field.
"""
import hashlib
import hmac
import json
import logging
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone

from flask import Blueprint, current_app, g, jsonify, request

from .. import db
from ..ai.receptionist import Receptionist, detect_intent, hindi_or_marathi
from ..ai.triage import triage
from ..auth import FRONT_DESK, ApiError, audit, roles_required
from .. import market
from ..india import is_devanagari
from ..uae import is_arabic
from ..utils import body, require

log = logging.getLogger(__name__)

webhook_bp = Blueprint("whatsapp_webhook", __name__)
api_bp = Blueprint("whatsapp", __name__, url_prefix="/api/whatsapp")

MAX_TEXT = 4096          # WhatsApp text body limit
MAX_INTERACTIVE_BODY = 1024
MAX_BUTTON_TITLE = 20
MAX_ROW_TITLE = 24
MAX_ROW_DESC = 72
SERVICE_WINDOW = timedelta(hours=24)

OPT_OUT = {"stop", "unsubscribe", "ايقاف", "إيقاف", "الغاء الاشتراك", "बंद करें", "बंद"}
OPT_IN = {"start", "subscribe", "اشتراك", "शुरू करें"}

MENU = {
    "en": [("menu:book", "Book appointment", "I want to book an appointment"),
           ("menu:mine", "My appointments", "show my appointments"),
           ("menu:human", "Talk to staff", "talk to a real person")],
    "ar": [("menu:book", "حجز موعد", "أريد حجز موعد"),
           ("menu:mine", "مواعيدي", "مواعيدي"),
           ("menu:human", "التحدث مع موظف", "أريد التحدث مع موظف")],
    "hi": [("menu:book", "अपॉइंटमेंट बुक करें", "अपॉइंटमेंट बुक करना है"),
           ("menu:mine", "मेरी अपॉइंटमेंट", "मेरी अपॉइंटमेंट"),
           ("menu:human", "स्टाफ से बात करें", "स्टाफ से बात करनी है")],
    "mr": [("menu:book", "अपॉइंटमेंट बुक करा", "अपॉइंटमेंट बुक करायची आहे"),
           ("menu:mine", "माझी अपॉइंटमेंट", "माझी अपॉइंटमेंट"),
           ("menu:human", "स्टाफशी बोला", "माणसाशी बोलायचे आहे")],
}
MENU_TEXT = {item[0]: item[2] for items in MENU.values() for item in items}
CHOOSE = {"en": "Choose", "ar": "اختر", "hi": "चुनें", "mr": "निवडा"}
MORE = {"en": ("More options", "Show other times"), "ar": ("المزيد", "مواعيد أخرى"), "hi": ("और विकल्प", "दूसरे समय देखें"),
        "mr": ("आणखी पर्याय", "इतर वेळा पहा")}


# ------------------------------------------------------------------ helpers
def cfg(key):
    return current_app.config[f"WHATSAPP_{key}"]


def verify_signature(raw_body, header, app_secret):
    """Meta signs the raw body with HMAC-SHA256 keyed by the app secret."""
    if not header or not header.startswith("sha256=") or not app_secret:
        return False
    expected = hmac.new(app_secret.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header[7:])


def to_e164(wa_id):
    return "+" + wa_id.lstrip("+")


def _clip(text, n):
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[: n - 1] + "…"


def _utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _default_transport(url, payload, token):
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), method="POST", headers={
        "Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except ValueError:
            return e.code, {"error": {"message": str(e)}}
    except (urllib.error.URLError, TimeoutError) as e:
        return 0, {"error": {"message": f"network error: {e}"}}


def send(to_wa_id, payload, msg_type="text", body_text=None, appointment_id=None):
    """Send any message payload; records it in whatsapp_messages. Returns (ok, record_id)."""
    url = f"https://graph.facebook.com/{cfg('GRAPH_VERSION')}/{cfg('PHONE_NUMBER_ID')}/messages"
    full = {"messaging_product": "whatsapp", "recipient_type": "individual", "to": to_wa_id.lstrip("+"), **payload}
    transport = current_app.extensions.get("whatsapp_transport", _default_transport)
    status, resp = transport(url, full, cfg("ACCESS_TOKEN"))
    ok = 200 <= status < 300 and resp.get("messages")
    wamid = resp["messages"][0]["id"] if ok else None
    err = None if ok else (resp.get("error", {}).get("message") or f"HTTP {status}")
    if err:
        log.warning("WhatsApp send to %s failed: %s", to_wa_id, err)
    rid = db.insert("whatsapp_messages", {
        "wamid": wamid, "direction": "out", "phone": to_wa_id.lstrip("+"), "msg_type": msg_type,
        "body": body_text, "status": "sent" if ok else "failed", "error": err, "appointment_id": appointment_id,
    })
    return bool(ok), rid


def send_text(to, text):
    return send(to, {"type": "text", "text": {"preview_url": False, "body": text[:MAX_TEXT]}}, "text", text)


def send_buttons(to, text, buttons):
    payload = {"type": "interactive", "interactive": {
        "type": "button", "body": {"text": text[:MAX_INTERACTIVE_BODY]},
        "action": {"buttons": [{"type": "reply", "reply": {"id": bid, "title": _clip(title, MAX_BUTTON_TITLE)}}
                               for bid, title in buttons[:3]]}}}
    return send(to, payload, "interactive", text)


def send_list(to, text, rows, lang="en"):
    payload = {"type": "interactive", "interactive": {
        "type": "list", "body": {"text": text[:MAX_INTERACTIVE_BODY]},
        "action": {"button": CHOOSE.get(lang, "Choose"), "sections": [{"title": _clip(CHOOSE.get(lang, "Choose"), 24), "rows": [
            {"id": rid, "title": _clip(title, MAX_ROW_TITLE), "description": _clip(desc, MAX_ROW_DESC)}
            for rid, title, desc in rows[:10]]}]}}}
    return send(to, payload, "interactive", text)


def send_template(to, name, lang_code, params, appointment_id=None):
    payload = {"type": "template", "template": {
        "name": name, "language": {"code": lang_code},
        "components": [{"type": "body", "parameters": [{"type": "text", "text": str(p)} for p in params]}]}}
    return send(to, payload, "template", f"[template {name}] " + " | ".join(map(str, params)), appointment_id)


# ------------------------------------------------------------------ inbound parsing
def parse_webhook(payload):
    """Return (messages, statuses) from a Meta webhook payload."""
    messages, statuses = [], []
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            names = {c.get("wa_id"): c.get("profile", {}).get("name") for c in value.get("contacts", [])}
            for m in value.get("messages", []):
                mtype = m.get("type")
                text = None
                if mtype == "text":
                    text = m.get("text", {}).get("body")
                elif mtype == "interactive":
                    inter = m.get("interactive", {})
                    reply = inter.get("button_reply") or inter.get("list_reply") or {}
                    text = MENU_TEXT.get(reply.get("id"), reply.get("id") if reply.get("id", "").isdigit() or
                                         reply.get("id") == "more" else reply.get("title"))
                elif mtype == "button":  # quick-reply button on a template
                    text = m.get("button", {}).get("text")
                messages.append({"wamid": m.get("id"), "from": m.get("from"), "type": mtype, "text": text,
                                 "name": names.get(m.get("from"))})
            for s in value.get("statuses", []):
                errors = s.get("errors") or []
                statuses.append({"wamid": s.get("id"), "status": s.get("status"),
                                 "error": errors[0].get("title") if errors else None})
    return messages, statuses


# ------------------------------------------------------------------ conversation handling
def _set_opt_out(wa_id, value):
    phone = market.current().normalize_phone(to_e164(wa_id)) or to_e164(wa_id)
    db.execute("UPDATE patients SET whatsapp_opt_out = ? WHERE phone = ?", (value, phone))


def _deliver_bot_reply(wa_id, result):
    """Turn a receptionist result into the best WhatsApp message type."""
    lang, text, intent = result.get("language", "en"), result["reply"], result["intent"]
    if intent == "offer_slots" and result.get("slots"):
        rows = [(str(i), s["start_time"].replace("T", " ")[5:], f"{s['doctor_name']} · {s['department_name']}")
                for i, s in enumerate(result["slots"], 1)]
        rows.append(("more", *MORE.get(lang, MORE["en"])))
        return send_list(wa_id, text, rows, lang)
    if intent == "cancel" and result.get("appointments"):
        rows = [(str(i), a["start_time"].replace("T", " ")[5:], a["doctor"]) for i, a in enumerate(result["appointments"], 1)]
        return send_list(wa_id, text, rows, lang)
    if intent in ("greet", "reset"):
        return send_buttons(wa_id, text, [(bid, title) for bid, title, _ in MENU.get(lang, MENU["en"])])
    return send_text(wa_id, text)


def handle_message(msg):
    wa_id = msg["from"]
    # Meta retries deliveries: the message id makes processing idempotent
    if msg.get("wamid") and db.query("SELECT id FROM whatsapp_messages WHERE wamid = ?", (msg["wamid"],), one=True):
        return "duplicate"
    db.insert("whatsapp_messages", {"wamid": msg.get("wamid"), "direction": "in", "phone": wa_id,
                                    "msg_type": msg.get("type") or "unknown", "body": msg.get("text"), "status": "received"})
    text = (msg.get("text") or "").strip()
    if not text:
        m = market.current()
        second = "hi" if m.code == "IN" else "ar"
        notes = {"ar": "عذراً، أستطيع قراءة الرسائل النصية فقط. في حالات الطوارئ {e}.",
                 "hi": "माफ़ कीजिए, मैं केवल टेक्स्ट संदेश पढ़ सकती हूं। आपात स्थिति में {e}।"}
        send_text(wa_id, f"Sorry, I can only read text messages. Please type your question. In an emergency "
                         f"{m.emergency['en']}.\n" + notes[second].format(e=m.text(m.emergency, second)))
        return "unsupported"

    lowered = text.lower()
    if lowered in OPT_OUT:
        _set_opt_out(wa_id, 1)
        send_text(wa_id, "تم إيقاف رسائل التذكير. أرسل START لإعادة تفعيلها." if is_arabic(text) else
                  "अब आपको रिमाइंडर संदेश नहीं भेजे जाएंगे। फिर से शुरू करने के लिए START लिखें।" if is_devanagari(text) else
                  "You will no longer receive reminder messages. Reply START to turn them back on.")
        return "opt_out"
    if lowered in OPT_IN:
        _set_opt_out(wa_id, 0)
        send_text(wa_id, "Reminders are turned on again. ✅")
        return "opt_in"

    session_id = f"wa:{wa_id}"
    session = db.query("SELECT needs_human FROM chat_sessions WHERE id = ?", (session_id,), one=True)
    if session and session["needs_human"]:
        if detect_intent(text) == "reset":
            db.execute("UPDATE chat_sessions SET needs_human = 0 WHERE id = ?", (session_id,))
        else:
            # A staff member owns this conversation; the bot stays quiet except for emergencies.
            db.insert("chat_messages", {"session_id": session_id, "sender": "user", "message": text})
            db.execute("UPDATE chat_sessions SET last_user_message_at = datetime('now') WHERE id = ?", (session_id,))
            tri = triage(text, lang="ar" if is_arabic(text) else (hindi_or_marathi(text) or "hi") if is_devanagari(text) else "en")
            if tri["emergency"]:
                send_text(wa_id, Receptionist(session_id, "whatsapp", to_e164(wa_id)).t(
                    "emergency", flags=", ".join(tri["red_flags"]) or tri["label"]))
            return "queued_for_staff"

    bot = Receptionist(session_id, channel="whatsapp", phone=to_e164(wa_id))
    result = bot.handle(text)
    _deliver_bot_reply(wa_id, result)
    return result["intent"]


# ------------------------------------------------------------------ webhook endpoints
@webhook_bp.get("/webhooks/whatsapp")
def verify():
    if not cfg("ENABLED"):
        return "WhatsApp channel disabled", 404
    if (request.args.get("hub.mode") == "subscribe" and cfg("VERIFY_TOKEN")
            and hmac.compare_digest(request.args.get("hub.verify_token", ""), cfg("VERIFY_TOKEN"))):
        return request.args.get("hub.challenge", ""), 200, {"Content-Type": "text/plain"}
    return "Verification failed", 403


@webhook_bp.post("/webhooks/whatsapp")
def receive():
    if not cfg("ENABLED"):
        return "WhatsApp channel disabled", 404
    raw = request.get_data()
    if not verify_signature(raw, request.headers.get("X-Hub-Signature-256", ""), cfg("APP_SECRET")):
        log.warning("Rejected WhatsApp webhook with bad signature from %s", request.remote_addr)
        return "Invalid signature", 403
    try:
        payload = json.loads(raw or b"{}")
    except ValueError:
        return "Bad JSON", 400
    messages, statuses = parse_webhook(payload)
    results = []
    for s in statuses:
        db.execute("UPDATE whatsapp_messages SET status = ?, error = COALESCE(?, error), updated_at = datetime('now') "
                   "WHERE wamid = ?", (s["status"], s["error"], s["wamid"]))
    for m in messages:
        try:
            results.append(handle_message(m))
        except Exception:  # never make Meta retry because of our bug; log and continue
            log.exception("Failed to handle WhatsApp message %s", m.get("wamid"))
            db.get_db().rollback()
            results.append("error")
    # Always 200 quickly so Meta does not retry delivered events
    return jsonify({"ok": True, "processed": results})


# ------------------------------------------------------------------ staff API
@api_bp.get("/status")
@roles_required("admin")
def status():
    return jsonify({
        "enabled": cfg("ENABLED"),
        "configured": {k.lower(): bool(cfg(k)) for k in ("VERIFY_TOKEN", "APP_SECRET", "ACCESS_TOKEN", "PHONE_NUMBER_ID")},
        "graph_version": cfg("GRAPH_VERSION"),
        "reminder_template": cfg("REMINDER_TEMPLATE"),
        "webhook_path": "/webhooks/whatsapp",
    })


@api_bp.get("/conversations")
@roles_required(*FRONT_DESK)
def conversations():
    only = request.args.get("needs_human") == "1"
    rows = db.query(
        "SELECT cs.id, cs.needs_human, cs.language, cs.last_user_message_at, cs.updated_at, cs.patient_id, "
        "p.first_name || ' ' || p.last_name AS patient_name, p.mrn FROM chat_sessions cs "
        "LEFT JOIN patients p ON p.id = cs.patient_id WHERE cs.channel = 'whatsapp'"
        + (" AND cs.needs_human = 1" if only else "") + " ORDER BY cs.updated_at DESC LIMIT 200")
    for r in rows:
        r["wa_id"] = r["id"][3:]
    return jsonify(rows)


@api_bp.get("/conversations/<wa_id>")
@roles_required(*FRONT_DESK)
def conversation(wa_id):
    msgs = db.query("SELECT direction, msg_type, body, status, error, created_at FROM whatsapp_messages "
                    "WHERE phone = ? ORDER BY id", (wa_id,))
    audit("read", "whatsapp_conversation", wa_id)
    return jsonify(msgs)


def _in_service_window(wa_id):
    last = db.query("SELECT MAX(created_at) AS t FROM whatsapp_messages WHERE phone = ? AND direction = 'in'",
                    (wa_id,), one=True)["t"]
    return bool(last) and datetime.fromisoformat(last.replace(" ", "T")) >= _utcnow() - SERVICE_WINDOW


@api_bp.post("/conversations/<wa_id>/reply")
@roles_required(*FRONT_DESK)
def staff_reply(wa_id):
    d = body()
    require(d, "text")
    if not _in_service_window(wa_id):
        raise ApiError("More than 24 hours since the patient's last message; WhatsApp only allows an approved "
                       "template now", 409)
    ok, rid = send_text(wa_id, f"{d['text']}\n— {g.user['full_name']}")
    session_id = f"wa:{wa_id}"
    db.insert("chat_messages", {"session_id": session_id, "sender": "bot", "message": d["text"], "intent": "staff_reply"})
    if d.get("resolve"):
        db.execute("UPDATE chat_sessions SET needs_human = 0 WHERE id = ?", (session_id,))
    audit("whatsapp_reply", "whatsapp_conversation", wa_id)
    if not ok:
        raise ApiError("WhatsApp did not accept the message", 502, {"message_id": rid})
    return jsonify({"ok": True, "message_id": rid})


@api_bp.post("/conversations/<wa_id>/resolve")
@roles_required(*FRONT_DESK)
def resolve(wa_id):
    db.execute("UPDATE chat_sessions SET needs_human = 0 WHERE id = ?", (f"wa:{wa_id}",))
    audit("whatsapp_resolve", "whatsapp_conversation", wa_id)
    return jsonify({"ok": True})


def send_reminders(for_date=None):
    """Send template reminders for booked appointments on `for_date` (default: tomorrow)."""
    day = for_date or (date.today() + timedelta(days=1))
    start, end = day.isoformat(), (day + timedelta(days=1)).isoformat()
    rows = db.query(
        "SELECT a.id, a.start_time, p.first_name, p.phone, p.preferred_language, s.full_name AS doctor_name "
        "FROM appointments a JOIN patients p ON p.id = a.patient_id JOIN staff s ON s.id = a.doctor_id "
        "WHERE a.status = 'booked' AND a.start_time >= ? AND a.start_time < ? AND a.reminder_sent_at IS NULL "
        "AND p.phone IS NOT NULL AND p.whatsapp_opt_out = 0 ORDER BY a.start_time", (start, end))
    sent = failed = 0
    for r in rows:
        when = datetime.fromisoformat(r["start_time"])
        lang = {"mr": "hi"}.get(r["preferred_language"], r["preferred_language"])  # Marathi: Hindi template
        lang = lang if lang in ("ar", "hi") else "en"
        ok, _ = send_template(r["phone"], cfg("REMINDER_TEMPLATE"), cfg(f"REMINDER_TEMPLATE_LANG_{lang.upper()}"),
                              [r["first_name"], r["doctor_name"], when.strftime("%a %d %b, %H:%M")], appointment_id=r["id"])
        if ok:
            db.execute("UPDATE appointments SET reminder_sent_at = datetime('now') WHERE id = ?", (r["id"],))
            sent += 1
        else:
            failed += 1
    return {"date": start, "eligible": len(rows), "sent": sent, "failed": failed}


@api_bp.post("/reminders")
@roles_required("receptionist")
def reminders():
    d = body()
    try:
        day = date.fromisoformat(d["date"]) if d.get("date") else None
    except ValueError:
        raise ApiError("date must be YYYY-MM-DD", 422)
    if not cfg("ENABLED"):
        raise ApiError("WhatsApp channel is disabled", 409)
    result = send_reminders(day)
    audit("whatsapp_reminders", "appointment", detail=json.dumps(result))
    return jsonify(result)

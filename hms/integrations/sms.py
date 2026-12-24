"""SMS for patients without WhatsApp: OPD token, appointment reminder, lab report ready, bill.

India: every commercial SMS must go through TRAI's DLT system. The hospital registers itself
(entity ID), a 6-letter sender header (e.g. SNJVNI) and each message template; the text sent
must match the registered template, with variables in the places registered as {#var#}.
Put the template IDs in HMS_SMS_DLT_TEMPLATES as JSON, e.g. {"token": "1107...", "lab_ready": "1107..."}.

Providers:
  log  - write the message to the log and the sms_messages table only (default, for demos)
  http - POST JSON to a gateway URL (most Indian gateways - MSG91, Gupshup, Kaleyra, Exotel,
         Twilio via a small adapter - accept a JSON call like this; adjust _http_payload if yours differs)
"""
import json
import logging
import urllib.error
import urllib.request

from flask import current_app

from .. import db

log = logging.getLogger("hms.sms")

# Keep these in step with the templates registered on DLT (Hindi needs a Unicode template).
TEMPLATES = {
    "token": {
        "en": "{facility}: Your OPD token is {token} for {department}. Please wait near {room}. Approx wait {wait} min.",
        "hi": "{facility}: आपका OPD टोकन {token} ({department}) है। कृपया {room} के पास प्रतीक्षा करें। लगभग {wait} मिनट।",
        "mr": "{facility}: तुमचा OPD टोकन {token} ({department}) आहे. कृपया {room} जवळ थांबा. साधारण {wait} मिनिटे.",
    },
    "reminder": {
        "en": "{facility}: Reminder - appointment with {doctor} on {when}. Reply/call {contact} to change.",
        "hi": "{facility}: याद दिलाना - {doctor} के साथ {when} को अपॉइंटमेंट है। बदलने के लिए {contact} पर कॉल करें।",
        "mr": "{facility}: आठवण - {doctor} यांच्यासोबत {when} रोजी अपॉइंटमेंट आहे. बदलण्यासाठी {contact} वर कॉल करा.",
    },
    "lab_ready": {
        "en": "{facility}: Your lab report {order} is ready. Collect it from the lab counter or ask your doctor.",
        "hi": "{facility}: आपकी लैब रिपोर्ट {order} तैयार है। लैब काउंटर से लें या अपने डॉक्टर से पूछें।",
        "mr": "{facility}: तुमचा लॅब रिपोर्ट {order} तयार आहे. लॅब काउंटरवरून घ्या किंवा डॉक्टरांना विचारा.",
    },
    "bill": {
        "en": "{facility}: Bill {invoice} amount {amount}. Pay at the counter or by UPI to {upi}.",
        "hi": "{facility}: बिल {invoice} राशि {amount}। काउंटर पर या UPI ({upi}) से भुगतान करें।",
        "mr": "{facility}: बिल {invoice} रक्कम {amount}. काउंटरवर किंवा UPI ({upi}) ने भरा.",
    },
}


def render(template, lang, **params):
    table = TEMPLATES[template]
    text = table.get(lang) or table["en"]
    params.setdefault("facility", current_app.config.get("FACILITY_NAME", ""))
    params.setdefault("contact", current_app.config.get("FACILITY_PHONE") or "")
    return text.format(**{k: ("" if v is None else v) for k, v in params.items()})


def _dlt_template_id(template):
    try:
        return json.loads(current_app.config.get("SMS_DLT_TEMPLATES") or "{}").get(template)
    except ValueError:
        return None


def _http_payload(phone, text, template_id):
    c = current_app.config
    return {"to": phone, "sender": c["SMS_SENDER_ID"], "message": text, "unicode": any(ord(ch) > 127 for ch in text),
            "dlt_entity_id": c.get("SMS_DLT_ENTITY_ID") or None, "dlt_template_id": template_id}


def _http_transport(url, payload, api_key):
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), method="POST", headers={
        "Authorization": f"Bearer {api_key}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, {"error": str(e)}
    except (urllib.error.URLError, TimeoutError, ValueError) as e:
        return 0, {"error": f"network error: {e}"}


def opted_out(phone):
    row = db.query("SELECT sms_opt_out FROM patients WHERE phone = ? ORDER BY id LIMIT 1", (phone,), one=True)
    return bool(row and row["sms_opt_out"])


def send(phone, template, lang="en", **params):
    """Send one templated SMS. Returns the sms_messages row (status: logged, sent, failed, skipped)."""
    c = current_app.config
    text = render(template, lang, **params)
    tid = _dlt_template_id(template)
    rec = {"phone": phone or "", "template": template, "body": text, "dlt_template_id": tid}
    if not phone:
        rec.update(status="skipped", error="no phone number")
    elif not c.get("SMS_ENABLED"):
        rec.update(status="skipped", error="SMS disabled")
    elif opted_out(phone):
        rec.update(status="skipped", error="patient opted out of SMS")
    elif c.get("SMS_PROVIDER", "log") == "log":
        log.info("SMS to %s [%s]: %s", phone, template, text)
        rec["status"] = "logged"
    else:
        transport = current_app.extensions.get("sms_transport", _http_transport)
        status, resp = transport(c["SMS_HTTP_URL"], _http_payload(phone, text, tid), c["SMS_API_KEY"])
        ok = 200 <= status < 300
        rec.update(status="sent" if ok else "failed", provider_id=str(resp.get("id") or resp.get("request_id") or "") or None,
                   error=None if ok else str(resp.get("error") or f"HTTP {status}"))
        if not ok:
            log.warning("SMS to %s failed: %s", phone, rec["error"])
    rid = db.insert("sms_messages", rec)
    return db.query("SELECT * FROM sms_messages WHERE id = ?", (rid,), one=True)


def lang_for(patient):
    lang = (patient or {}).get("preferred_language") or "en"
    return lang if lang in ("hi", "mr") else "en"


def send_reminders(for_date=None):
    """SMS reminders for tomorrow's booked appointments (for patients who opted out of / lack WhatsApp)."""
    from datetime import date, datetime, timedelta
    day = for_date or (date.today() + timedelta(days=1))
    rows = db.query(
        "SELECT a.id, a.start_time, p.phone, p.preferred_language, s.full_name AS doctor_name "
        "FROM appointments a JOIN patients p ON p.id = a.patient_id JOIN staff s ON s.id = a.doctor_id "
        "WHERE a.status = 'booked' AND a.start_time >= ? AND a.start_time < ? AND a.reminder_sent_at IS NULL "
        "AND p.phone IS NOT NULL AND p.sms_opt_out = 0", (day.isoformat(), (day + timedelta(days=1)).isoformat()))
    out = {"date": day.isoformat(), "eligible": len(rows), "sent": 0, "failed": 0}
    for r in rows:
        when = datetime.fromisoformat(r["start_time"]).strftime("%d-%m-%Y %I:%M %p")
        m = send(r["phone"], "reminder", lang_for(r), doctor=r["doctor_name"], when=when)
        if m["status"] in ("sent", "logged"):
            db.execute("UPDATE appointments SET reminder_sent_at = datetime('now') WHERE id = ?", (r["id"],))
            out["sent"] += 1
        else:
            out["failed"] += 1
    return out

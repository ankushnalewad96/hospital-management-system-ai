import hashlib
import hmac
import json
from datetime import date, datetime, timedelta

import pytest

from hms import db
from hms.integrations import whatsapp as wa

SECRET = b"test-app-secret"
KNOWN = "971501234567"   # seeded patient Mohammed Al Ketbi (+971501234567)
_seq = iter(range(1, 10_000))


@pytest.fixture
def sent(app):
    """Capture outbound Graph API calls instead of hitting Meta."""
    calls = []

    def transport(url, payload, token):
        calls.append({"url": url, "payload": payload, "token": token})
        if payload.get("to") == "971000000000":
            return 400, {"error": {"message": "(#131030) Recipient phone number not in allowed list"}}
        return 200, {"messaging_product": "whatsapp", "messages": [{"id": f"wamid.OUT{len(calls)}"}]}
    app.extensions["whatsapp_transport"] = transport
    return calls


def _post(client, payload, secret=SECRET):
    raw = json.dumps(payload).encode()
    sig = "sha256=" + hmac.new(secret, raw, hashlib.sha256).hexdigest()
    return client.post("/webhooks/whatsapp", data=raw, headers={"X-Hub-Signature-256": sig,
                                                                "Content-Type": "application/json"})


def _msg(wa_id, text=None, interactive_id=None, wamid=None):
    m = {"from": wa_id, "id": wamid or f"wamid.IN{next(_seq)}", "timestamp": "1764590000"}
    if interactive_id:
        m.update(type="interactive", interactive={"type": "list_reply", "list_reply": {"id": interactive_id, "title": "x"}})
    else:
        m.update(type="text", text={"body": text})
    return {"object": "whatsapp_business_account", "entry": [{"id": "WABA", "changes": [{"field": "messages", "value": {
        "messaging_product": "whatsapp", "metadata": {"phone_number_id": "123456789"},
        "contacts": [{"profile": {"name": "Test"}, "wa_id": wa_id}], "messages": [m]}}]}]}


def test_webhook_verification(client):
    ok = client.get("/webhooks/whatsapp?hub.mode=subscribe&hub.verify_token=test-verify-token&hub.challenge=98765")
    assert ok.status_code == 200 and ok.get_data(as_text=True) == "98765"
    assert client.get("/webhooks/whatsapp?hub.mode=subscribe&hub.verify_token=wrong&hub.challenge=1").status_code == 403


def test_rejects_unsigned_or_forged_posts(client, sent):
    assert client.post("/webhooks/whatsapp", json=_msg(KNOWN, "hi")).status_code == 403
    assert _post(client, _msg(KNOWN, "hi"), secret=b"not-the-secret").status_code == 403
    assert sent == []


def test_disabled_channel_returns_404(app, client):
    app.config["WHATSAPP_ENABLED"] = False
    assert client.get("/webhooks/whatsapp?hub.mode=subscribe").status_code == 404


def test_known_patient_books_via_interactive_list(client, sent):
    r = _post(client, _msg(KNOWN, "I have a toothache"))
    assert r.status_code == 200 and r.json["processed"] == ["offer_slots"]
    out = sent[-1]
    assert out["url"].endswith("/v24.0/123456789/messages") and out["token"] == "test-access-token"
    inter = out["payload"]["interactive"]
    assert out["payload"]["to"] == KNOWN and inter["type"] == "list"
    rows = inter["action"]["sections"][0]["rows"]
    assert rows[0]["id"] == "1" and rows[-1]["id"] == "more"
    assert all(len(row["title"]) <= 24 and len(row["description"]) <= 72 for row in rows)
    # Patient taps the first option
    r = _post(client, _msg(KNOWN, interactive_id="1"))
    assert r.json["processed"] == ["booked"]
    assert "Booked" in sent[-1]["payload"]["text"]["body"]
    with client.application.app_context():
        appt = db.query("SELECT * FROM appointments WHERE source = 'ai_receptionist' AND patient_id = 1", one=True)
        assert appt and appt["status"] == "booked"


def test_greeting_gets_menu_buttons(client, sent):
    _post(client, _msg(KNOWN, "hello"))
    buttons = sent[-1]["payload"]["interactive"]["action"]["buttons"]
    assert [b["reply"]["id"] for b in buttons] == ["menu:book", "menu:mine", "menu:human"]
    assert all(len(b["reply"]["title"]) <= 20 for b in buttons)


def test_duplicate_delivery_processed_once(client, sent):
    payload = _msg(KNOWN, "what are the visiting hours?", wamid="wamid.DUP1")
    assert _post(client, payload).json["processed"] == ["faq"]
    assert _post(client, payload).json["processed"] == ["duplicate"]
    assert len(sent) == 1


def test_unknown_number_registers_with_whatsapp_phone(client, sent):
    new = "971559990000"
    assert _post(client, _msg(new, "I want to book an appointment")).json["processed"] == ["book"]
    assert "full name" in sent[-1]["payload"]["text"]["body"]
    r = _post(client, _msg(new, "Sara Ahmed"))
    assert r.json["processed"] == ["book"]
    assert "MRN" in sent[-1]["payload"]["text"]["body"]
    with client.application.app_context():
        p = db.query("SELECT * FROM patients WHERE phone = '+971559990000'", one=True)
        assert p["first_name"] == "Sara" and p["last_name"] == "Ahmed"


def test_status_updates_and_failed_sends(client, sent):
    _post(client, _msg(KNOWN, "is there parking?"))
    wamid = sent[-1] and "wamid.OUT1"
    status = {"object": "whatsapp_business_account", "entry": [{"changes": [{"field": "messages", "value": {
        "statuses": [{"id": wamid, "status": "read", "timestamp": "1", "recipient_id": KNOWN}]}}]}]}
    assert _post(client, status).status_code == 200
    with client.application.app_context():
        assert db.query("SELECT status FROM whatsapp_messages WHERE wamid = ?", (wamid,), one=True)["status"] == "read"
        ok, rid = wa.send_text("971000000000", "hello")
        row = db.query("SELECT * FROM whatsapp_messages WHERE id = ?", (rid,), one=True)
        assert not ok and row["status"] == "failed" and "131030" in row["error"]


def test_handoff_staff_reply_and_emergency_override(client, login, sent):
    h = login("reception")
    _post(client, _msg(KNOWN, "can I talk to a real person"))
    convs = client.get("/api/whatsapp/conversations?needs_human=1", headers=h).json
    assert [c["wa_id"] for c in convs] == [KNOWN] and convs[0]["patient_name"] == "Mohammed Al Ketbi"
    n = len(sent)
    assert _post(client, _msg(KNOWN, "hello? anyone there")).json["processed"] == ["queued_for_staff"]
    assert len(sent) == n  # bot stays quiet while staff own the chat
    _post(client, _msg(KNOWN, "my father has chest pain"))
    assert "998" in sent[-1]["payload"]["text"]["body"]  # ...except for emergencies
    r = client.post(f"/api/whatsapp/conversations/{KNOWN}/reply", headers=h,
                    json={"text": "Hi Mohammed, how can we help?", "resolve": True})
    assert r.status_code == 200 and "Grace Dela Cruz" in sent[-1]["payload"]["text"]["body"]
    assert client.get("/api/whatsapp/conversations?needs_human=1", headers=h).json == []
    history = client.get(f"/api/whatsapp/conversations/{KNOWN}", headers=h).json
    assert {m["direction"] for m in history} == {"in", "out"}


def test_staff_reply_blocked_outside_24h_window(client, login, sent):
    h = login("reception")
    r = client.post("/api/whatsapp/conversations/971524445566/reply", headers=h, json={"text": "hi"})
    assert r.status_code == 409 and "template" in r.json["error"]


def test_reminders_use_template_and_respect_opt_out(client, login, sent):
    h = login("reception")
    tomorrow = date.today() + timedelta(days=1)
    with client.application.app_context():
        for pid, hour in ((1, 10), (2, 11)):
            start = datetime.combine(tomorrow, datetime.min.time()).replace(hour=hour)
            db.insert("appointments", {"patient_id": pid, "doctor_id": 1, "department_id": 2,
                                       "start_time": start.isoformat(timespec="minutes"),
                                       "end_time": (start + timedelta(minutes=20)).isoformat(timespec="minutes")})
    _post(client, _msg("971559876543", "STOP"))  # patient 2 opts out
    assert "no longer" in sent[-1]["payload"]["text"]["body"]
    n = len(sent)
    r = client.post("/api/whatsapp/reminders", headers=h, json={"date": tomorrow.isoformat()}).json
    assert r["eligible"] == 1 and r["sent"] == 1
    tpl = sent[n]["payload"]["template"]
    assert tpl["name"] == "appointment_reminder" and tpl["language"]["code"] == "ar"  # patient 1 prefers Arabic
    assert [p["text"] for p in tpl["components"][0]["parameters"]][:2] == ["Mohammed", "Dr. Ahmed Al Mansoori"]
    again = client.post("/api/whatsapp/reminders", headers=h, json={"date": tomorrow.isoformat()}).json
    assert again["eligible"] == 0  # never reminded twice


def test_parse_ignores_non_text_and_handles_media(client, sent):
    payload = _msg(KNOWN, "x")
    m = payload["entry"][0]["changes"][0]["value"]["messages"][0]
    m.pop("text")
    m["type"] = "image"
    assert _post(client, payload).json["processed"] == ["unsupported"]
    assert "only read text" in sent[-1]["payload"]["text"]["body"]


def test_status_endpoint_hides_secrets(client, admin):
    s = client.get("/api/whatsapp/status", headers=admin).json
    assert s["enabled"] and all(s["configured"].values())
    assert "test-app-secret" not in json.dumps(s) and "test-access-token" not in json.dumps(s)

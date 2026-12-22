import time

import pytest

from hms import create_app, db
from hms.config import TestConfig
from hms.security import password_problems, totp, verify_totp

STRONG = "Str0ng!Passw0rd#2026"


def test_password_policy():
    assert password_problems("short") and password_problems("alllowercase12345!")
    assert "must not contain the username" in password_problems("Ahmed!12345678", "ahmed")
    assert password_problems(STRONG, "nurse") == []


def test_totp_window():
    secret = "JBSWY3DPEHPK3PXP"
    now = time.time()
    assert verify_totp(secret, totp(secret, now - 30), for_time=now)
    assert not verify_totp(secret, totp(secret, now - 120), for_time=now)
    assert not verify_totp(secret, "abc123")


def test_lockout_after_failed_attempts(client, admin):
    for _ in range(5):
        assert client.post("/api/auth/login", json={"username": "billing", "password": "wrong"}).status_code == 401
    r = client.post("/api/auth/login", json={"username": "billing", "password": "Demo@12345"})
    assert r.status_code == 423  # correct password still refused while locked
    uid = [u for u in client.get("/api/auth/users", headers=admin).json if u["username"] == "billing"][0]["id"]
    client.post(f"/api/auth/users/{uid}/unlock", headers=admin)
    assert client.post("/api/auth/login", json={"username": "billing", "password": "Demo@12345"}).status_code == 200


def test_new_user_must_change_temporary_password(client, admin):
    weak = client.post("/api/auth/users", headers=admin, json={"username": "nurse2", "password": "password",
                                                                "full_name": "N Two", "role": "nurse"})
    assert weak.status_code == 422 and weak.json["details"]["problems"]
    assert client.post("/api/auth/users", headers=admin, json={"username": "nurse2", "password": STRONG,
                                                                "full_name": "N Two", "role": "nurse"}).status_code == 201
    tok = client.post("/api/auth/login", json={"username": "nurse2", "password": STRONG}).json
    h = {"Authorization": "Bearer " + tok["token"]}
    assert tok["user"]["restrictions"] == ["password_change_required"]
    r = client.get("/api/patients", headers=h)
    assert r.status_code == 403 and r.json["details"]["restrictions"] == ["password_change_required"]
    assert client.post("/api/auth/password", headers=h, json={"current_password": STRONG,
                                                              "new_password": STRONG}).status_code == 422
    assert client.post("/api/auth/password", headers=h, json={"current_password": STRONG,
                                                              "new_password": "An0ther!Strong#Pass"}).status_code == 200
    assert client.get("/api/patients", headers=h).status_code == 200


def test_two_step_login(client, login):
    h = login("dr.ahmed")
    setup = client.post("/api/auth/mfa/setup", headers=h).json
    assert setup["otpauth_uri"].startswith("otpauth://totp/")
    assert client.post("/api/auth/mfa/enable", headers=h, json={"code": "000000"}).status_code == 422
    assert client.post("/api/auth/mfa/enable", headers=h, json={"code": totp(setup["secret"])}).json["mfa_enabled"]
    with client.application.app_context():  # secret is encrypted at rest
        stored = db.query("SELECT mfa_secret FROM users WHERE username = 'dr.ahmed'", one=True)["mfa_secret"]
        assert stored and setup["secret"] not in stored
    step1 = client.post("/api/auth/login", json={"username": "dr.ahmed", "password": "Demo@12345"}).json
    assert step1["mfa_required"] and "token" not in step1
    assert client.post("/api/auth/login/mfa", json={"mfa_token": step1["mfa_token"], "code": "123456"}).status_code == 401
    ok = client.post("/api/auth/login/mfa", json={"mfa_token": step1["mfa_token"], "code": totp(setup["secret"])})
    assert ok.status_code == 200 and ok.json["user"]["mfa_enabled"]
    # the pending token is single-use
    assert client.post("/api/auth/login/mfa", json={"mfa_token": step1["mfa_token"],
                                                    "code": totp(setup["secret"])}).status_code == 401


def test_mfa_required_for_role(app, client):
    app.config["MFA_REQUIRED_ROLES"] = ["billing"]
    tok = client.post("/api/auth/login", json={"username": "billing", "password": "Demo@12345"}).json
    assert "mfa_setup_required" in tok["user"]["restrictions"]
    h = {"Authorization": "Bearer " + tok["token"]}
    assert client.get("/api/billing/invoices", headers=h).status_code == 403
    secret = client.post("/api/auth/mfa/setup", headers=h).json["secret"]
    client.post("/api/auth/mfa/enable", headers=h, json={"code": totp(secret)})
    assert client.get("/api/billing/invoices", headers=h).status_code == 200


def test_tokens_hashed_idle_timeout_and_logout(client, login):
    h = login("reception")
    raw = h["Authorization"][7:]
    with client.application.app_context():
        rows = db.query("SELECT * FROM auth_tokens")
        assert rows and all(raw not in str(r.values()) for r in rows)
        db.execute("UPDATE auth_tokens SET last_seen_at = '2000-01-01T00:00:00'")
    assert client.get("/api/auth/me", headers=h).status_code == 401  # idle session expired
    h = login("reception")
    assert client.post("/api/auth/logout", headers=h).status_code == 200
    assert client.get("/api/auth/me", headers=h).status_code == 401


def test_password_change_signs_out_other_sessions(client, admin):
    client.post("/api/auth/users", headers=admin, json={"username": "doc9", "password": STRONG, "full_name": "D",
                                                         "role": "doctor", "temporary_password": False})
    a = {"Authorization": "Bearer " + client.post("/api/auth/login", json={"username": "doc9", "password": STRONG}).json["token"]}
    b = {"Authorization": "Bearer " + client.post("/api/auth/login", json={"username": "doc9", "password": STRONG}).json["token"]}
    client.post("/api/auth/password", headers=a, json={"current_password": STRONG, "new_password": "N3w!Password#Ok"})
    assert client.get("/api/auth/me", headers=a).status_code == 200
    assert client.get("/api/auth/me", headers=b).status_code == 401


def test_rate_limit_on_login(app, client):
    app.config["RATE_LIMIT_LOGIN_PER_MIN"] = 3
    codes = [client.post("/api/auth/login", json={"username": "x", "password": "y"}).status_code for _ in range(4)]
    assert codes == [401, 401, 401, 429]


def test_production_refuses_unsafe_config():
    with pytest.raises(RuntimeError) as e:
        create_app(TestConfig, ENV="production")
    assert "HMS_SECRET_KEY" in str(e.value) and "HMS_SEED_DEMO_DATA" in str(e.value)


def test_security_headers(client):
    r = client.get("/api/health")
    assert r.headers["X-Content-Type-Options"] == "nosniff" and r.headers["Cache-Control"] == "no-store"


def test_public_demo_mode_protects_shared_accounts(app, client, admin):
    app.config["DEMO_MODE"] = True
    page = client.get("/").get_data(as_text=True)
    assert "fictional data" in page and "Admin@12345" in page
    assert client.get("/api/health").json["demo_mode"] is True
    # visitors cannot take over or lock the shared demo accounts
    r = client.post("/api/auth/password", headers=admin, json={"current_password": "Admin@12345",
                                                               "new_password": "Hijack!Passw0rd#1"})
    assert r.status_code == 403 and r.json["details"]["demo_mode"]
    assert client.post("/api/auth/mfa/setup", headers=admin).status_code == 403
    assert client.post("/api/auth/users", headers=admin, json={"username": "x", "password": "Str0ng!Passw0rd#2026",
                                                                "full_name": "X", "role": "admin"}).status_code == 403
    assert client.post("/api/ai/kb/documents", headers=admin, json={"title": "t", "content": "c"}).status_code == 403
    for _ in range(8):
        client.post("/api/auth/login", json={"username": "reception", "password": "wrong"})
    assert client.post("/api/auth/login", json={"username": "reception", "password": "Demo@12345"}).status_code == 200


def test_demo_banner_hidden_by_default(client):
    assert "fictional data" not in client.get("/").get_data(as_text=True)

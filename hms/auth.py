"""Authentication, two-step login (TOTP), role-based access control and audit logging.

Login flow
  1. POST /api/auth/login {username, password}
       -> {token, ...}                         normal sign-in
       -> {mfa_required: true, mfa_token}      user has two-step login enabled
  2. POST /api/auth/login/mfa {mfa_token, code} -> {token, ...}

A session can be *restricted*: the user must first change a temporary/expired
password or set up two-step login (if their role requires it). Restricted
sessions can only reach the endpoints in RESTRICTED_ALLOWED.
"""
from datetime import datetime, timedelta, timezone
from functools import wraps

from flask import Blueprint, current_app, g, jsonify, request
from werkzeug.security import check_password_hash, generate_password_hash

from . import db
from .security import (RateLimiter, decrypt_field, encrypt_field, hash_token, new_token, new_totp_secret,
                       otpauth_uri, password_problems, verify_totp)

bp = Blueprint("auth", __name__, url_prefix="/api/auth")
limiter = RateLimiter()

ALL_ROLES = ("admin", "doctor", "nurse", "receptionist", "pharmacist", "billing", "lab")
CLINICAL = ("admin", "doctor", "nurse")
FRONT_DESK = ("admin", "doctor", "nurse", "receptionist")
RESTRICTED_ALLOWED = {"auth.me", "auth.logout", "auth.change_password", "auth.mfa_setup", "auth.mfa_enable"}
MFA_PENDING_MINUTES = 5


class ApiError(Exception):
    def __init__(self, message, status=400, details=None):
        super().__init__(message)
        self.message, self.status, self.details = message, status, details


def _now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _iso(dt):
    return dt.isoformat(timespec="seconds")


def client_ip():
    return request.remote_addr or "unknown"


def block_in_demo(what="This action"):
    """Public demo: keep the shared demo accounts and content usable for every visitor."""
    if current_app.config.get("DEMO_MODE"):
        raise ApiError(f"{what} is disabled in the public demo", 403, {"demo_mode": True})


def rate_limit(bucket, limit):
    if not limiter.allow(f"{bucket}:{client_ip()}", limit):
        raise ApiError("Too many requests, please wait a minute and try again", 429)


# ------------------------------------------------------------------ users & tokens
def check_password_policy(password, username=""):
    problems = password_problems(password, username, current_app.config["PASSWORD_MIN_LENGTH"])
    if problems:
        raise ApiError("Password does not meet the policy: needs " + ", ".join(problems), 422, {"problems": problems})


def create_user(username, password, full_name, role, staff_id=None, must_change_password=False, enforce_policy=True):
    if enforce_policy:
        check_password_policy(password, username)
    return db.insert("users", {
        "username": username.strip().lower(),
        "password_hash": generate_password_hash(password),
        "full_name": full_name,
        "role": role,
        "staff_id": staff_id,
        "must_change_password": 1 if must_change_password else 0,
        "password_changed_at": _iso(_now()),
    })


def issue_token(user_id, kind="session"):
    token = new_token()
    now = _now()
    ttl = timedelta(minutes=MFA_PENDING_MINUTES) if kind == "mfa_pending" else \
        timedelta(hours=current_app.config["TOKEN_TTL_HOURS"])
    db.insert("auth_tokens", {"token_hash": hash_token(token), "user_id": user_id, "kind": kind,
                              "created_at": _iso(now), "expires_at": _iso(now + ttl), "last_seen_at": _iso(now)},
              returning_id=False)
    return token, now + ttl


def revoke_tokens(user_id, except_hash=None):
    if except_hash:
        db.execute("DELETE FROM auth_tokens WHERE user_id = ? AND token_hash != ?", (user_id, except_hash))
    else:
        db.execute("DELETE FROM auth_tokens WHERE user_id = ?", (user_id,))


def _restrictions(user):
    reasons = []
    if user.get("must_change_password"):
        reasons.append("password_change_required")
    max_age = current_app.config["PASSWORD_MAX_AGE_DAYS"]
    changed = user.get("password_changed_at")
    if max_age and changed and datetime.fromisoformat(changed) < _now() - timedelta(days=max_age):
        reasons.append("password_expired")
    if user["role"] in current_app.config["MFA_REQUIRED_ROLES"] and not user.get("mfa_enabled"):
        reasons.append("mfa_setup_required")
    return reasons


def _public_user(user):
    return {"id": user["id"], "username": user["username"], "full_name": user["full_name"], "role": user["role"],
            "staff_id": user.get("staff_id"), "mfa_enabled": bool(user.get("mfa_enabled")),
            "restrictions": _restrictions(user)}


def _session_response(user):
    token, expires = issue_token(user["id"])
    db.execute("UPDATE users SET failed_logins = 0, locked_until = NULL, last_login_at = ? WHERE id = ?",
               (_iso(_now()), user["id"]))
    audit("login", "user", user["id"], user=user)
    return jsonify({"token": token, "expires_at": _iso(expires) + "Z", "user": _public_user(user)})


def _load_user_from_request():
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer "):
        return None
    th = hash_token(header[7:].strip())
    row = db.query("SELECT u.*, t.expires_at, t.last_seen_at, t.token_hash FROM auth_tokens t "
                   "JOIN users u ON u.id = t.user_id WHERE t.token_hash = ? AND t.kind = 'session'", (th,), one=True)
    if not row or not row["active"]:
        return None
    now = _now()
    idle = timedelta(minutes=current_app.config["TOKEN_IDLE_MINUTES"])
    last_seen = datetime.fromisoformat(row["last_seen_at"]) if row["last_seen_at"] else now
    if row["expires_at"] < _iso(now) or (idle.total_seconds() and last_seen < now - idle):
        db.execute("DELETE FROM auth_tokens WHERE token_hash = ?", (th,))
        return None
    if now - last_seen > timedelta(seconds=60):  # avoid a write on every request
        db.execute("UPDATE auth_tokens SET last_seen_at = ? WHERE token_hash = ?", (_iso(now), th))
    row.pop("password_hash", None)
    row.pop("mfa_secret", None)
    return row


def roles_required(*roles):
    """Decorator: valid session whose role is in `roles` (admin always allowed; no roles = any staff)."""
    allowed = set(roles or ALL_ROLES) | {"admin"}

    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            user = _load_user_from_request()
            if not user:
                raise ApiError("Authentication required", 401)
            restrictions = _restrictions(user)
            if restrictions and request.endpoint not in RESTRICTED_ALLOWED:
                raise ApiError("Account action required before continuing", 403, {"restrictions": restrictions})
            if user["role"] not in allowed:
                audit("access_denied", request.endpoint or "?", detail=f"role={user['role']}", user=user)
                raise ApiError("You do not have permission for this action", 403)
            g.user = user
            return fn(*args, **kwargs)
        return wrapper
    return decorator


def audit(action, entity, entity_id=None, detail=None, user=None):
    user = user or g.get("user") or {}
    db.insert("audit_log", {
        "user_id": user.get("id"),
        "username": user.get("username", "anonymous"),
        "action": action,
        "entity": entity,
        "entity_id": None if entity_id is None else str(entity_id),
        "ip": request.remote_addr if request else None,
        "detail": detail,
        "ts": _iso(_now()).replace("T", " "),
    })


# ------------------------------------------------------------------ endpoints
@bp.post("/login")
def login():
    rate_limit("login", current_app.config["RATE_LIMIT_LOGIN_PER_MIN"])
    data = request.get_json(silent=True) or {}
    # Phones capitalise the first letter and keyboards add trailing spaces: usernames are case-insensitive
    username = str(data.get("username", "")).strip().lower()
    user = db.query("SELECT * FROM users WHERE LOWER(username) = ?", (username,), one=True)
    generic = ApiError("Invalid username or password", 401)
    if not user or not user["active"]:
        check_password_hash(generate_password_hash("x"), "y")  # keep timing similar for unknown users
        audit("login_failed", "user", detail=username, user={"username": username})
        raise generic
    demo = current_app.config.get("DEMO_MODE")
    if not demo and user["locked_until"] and user["locked_until"] > _iso(_now()):
        audit("login_locked", "user", user["id"], user=user)
        raise ApiError("Account temporarily locked after too many failed attempts", 423,
                       {"locked_until": user["locked_until"] + "Z"})
    if not check_password_hash(user["password_hash"], str(data.get("password", ""))):
        fails = (user["failed_logins"] or 0) + 1
        locked = None
        if fails >= current_app.config["LOCKOUT_THRESHOLD"] and not demo:
            locked = _iso(_now() + timedelta(minutes=current_app.config["LOCKOUT_MINUTES"]))
            fails = 0
        db.execute("UPDATE users SET failed_logins = ?, locked_until = ? WHERE id = ?", (fails, locked, user["id"]))
        audit("login_failed", "user", user["id"], detail="locked" if locked else None, user=user)
        raise generic
    if user["mfa_enabled"]:
        token, expires = issue_token(user["id"], kind="mfa_pending")
        return jsonify({"mfa_required": True, "mfa_token": token, "expires_at": _iso(expires) + "Z"})
    return _session_response(user)


@bp.post("/login/mfa")
def login_mfa():
    rate_limit("login", current_app.config["RATE_LIMIT_LOGIN_PER_MIN"])
    data = request.get_json(silent=True) or {}
    th = hash_token(str(data.get("mfa_token", "")))
    row = db.query("SELECT u.*, t.expires_at FROM auth_tokens t JOIN users u ON u.id = t.user_id "
                   "WHERE t.token_hash = ? AND t.kind = 'mfa_pending'", (th,), one=True)
    if not row or row["expires_at"] < _iso(_now()):
        raise ApiError("Sign-in expired, please log in again", 401)
    secret = decrypt_field(current_app.config["SECRET_KEY"], row["mfa_secret"])
    if not verify_totp(secret, data.get("code")):
        fails = (row["failed_logins"] or 0) + 1
        locked = None
        if fails >= current_app.config["LOCKOUT_THRESHOLD"]:
            locked = _iso(_now() + timedelta(minutes=current_app.config["LOCKOUT_MINUTES"]))
            db.execute("DELETE FROM auth_tokens WHERE token_hash = ?", (th,))
            fails = 0
        db.execute("UPDATE users SET failed_logins = ?, locked_until = ? WHERE id = ?", (fails, locked, row["id"]))
        audit("mfa_failed", "user", row["id"], user=row)
        raise ApiError("Invalid verification code", 401)
    db.execute("DELETE FROM auth_tokens WHERE token_hash = ?", (th,))
    return _session_response(row)


@bp.post("/logout")
@roles_required()
def logout():
    db.execute("DELETE FROM auth_tokens WHERE token_hash = ?", (g.user["token_hash"],))
    return jsonify({"ok": True})


@bp.get("/me")
@roles_required()
def me():
    return jsonify(_public_user(g.user))


@bp.post("/password")
@roles_required()
def change_password():
    block_in_demo("Changing passwords")
    d = request.get_json(silent=True) or {}
    user = db.query("SELECT * FROM users WHERE id = ?", (g.user["id"],), one=True)
    if not check_password_hash(user["password_hash"], str(d.get("current_password", ""))):
        audit("password_change_failed", "user", user["id"])
        raise ApiError("Current password is incorrect", 403)
    new = str(d.get("new_password", ""))
    check_password_policy(new, user["username"])
    if check_password_hash(user["password_hash"], new):
        raise ApiError("New password must be different from the current one", 422)
    db.execute("UPDATE users SET password_hash = ?, must_change_password = 0, password_changed_at = ? WHERE id = ?",
               (generate_password_hash(new), _iso(_now()), user["id"]))
    revoke_tokens(user["id"], except_hash=g.user["token_hash"])  # sign out other devices
    audit("password_change", "user", user["id"])
    return jsonify({"ok": True})


@bp.post("/mfa/setup")
@roles_required()
def mfa_setup():
    """Start two-step login: returns a secret to scan into an authenticator app."""
    block_in_demo("Two-step login setup")
    if g.user.get("mfa_enabled"):
        raise ApiError("Two-step login is already enabled", 409)
    secret = new_totp_secret()
    db.execute("UPDATE users SET mfa_secret = ? WHERE id = ?",
               (encrypt_field(current_app.config["SECRET_KEY"], secret), g.user["id"]))
    return jsonify({"secret": secret,
                    "otpauth_uri": otpauth_uri(secret, g.user["username"], current_app.config["MFA_ISSUER"])})


@bp.post("/mfa/enable")
@roles_required()
def mfa_enable():
    block_in_demo("Two-step login setup")
    row = db.query("SELECT mfa_secret FROM users WHERE id = ?", (g.user["id"],), one=True)
    if not row["mfa_secret"]:
        raise ApiError("Call /api/auth/mfa/setup first", 409)
    secret = decrypt_field(current_app.config["SECRET_KEY"], row["mfa_secret"])
    if not verify_totp(secret, (request.get_json(silent=True) or {}).get("code")):
        raise ApiError("Invalid verification code", 422)
    db.execute("UPDATE users SET mfa_enabled = 1 WHERE id = ?", (g.user["id"],))
    audit("mfa_enabled", "user", g.user["id"])
    return jsonify({"ok": True, "mfa_enabled": True})


@bp.post("/mfa/disable")
@roles_required()
def mfa_disable():
    block_in_demo("Two-step login changes")
    d = request.get_json(silent=True) or {}
    row = db.query("SELECT * FROM users WHERE id = ?", (g.user["id"],), one=True)
    secret = decrypt_field(current_app.config["SECRET_KEY"], row["mfa_secret"]) if row["mfa_secret"] else None
    if not check_password_hash(row["password_hash"], str(d.get("password", ""))) or not verify_totp(secret, d.get("code")):
        raise ApiError("Password and current verification code are required", 403)
    if g.user["role"] in current_app.config["MFA_REQUIRED_ROLES"]:
        raise ApiError("Two-step login is mandatory for your role", 409)
    db.execute("UPDATE users SET mfa_enabled = 0, mfa_secret = NULL WHERE id = ?", (g.user["id"],))
    audit("mfa_disabled", "user", g.user["id"])
    return jsonify({"ok": True, "mfa_enabled": False})


# ------------------------------------------------------------------ admin user management
@bp.get("/users")
@roles_required("admin")
def list_users():
    return jsonify(db.query("SELECT id, username, full_name, role, staff_id, active, mfa_enabled, must_change_password, "
                            "locked_until, last_login_at, password_changed_at, created_at FROM users ORDER BY username"))


@bp.post("/users")
@roles_required("admin")
def add_user():
    block_in_demo("Creating users")
    d = request.get_json(silent=True) or {}
    missing = [k for k in ("username", "password", "full_name", "role") if not d.get(k)]
    if missing:
        raise ApiError("Missing fields", 422, {"missing": missing})
    if d["role"] not in ALL_ROLES:
        raise ApiError("Invalid role", 422, {"allowed": ALL_ROLES})
    d["username"] = str(d["username"]).strip().lower()
    if db.query("SELECT id FROM users WHERE LOWER(username) = ?", (d["username"],), one=True):
        raise ApiError("Username already exists", 409)
    # The admin sets a temporary password; the user must change it at first sign-in.
    uid = create_user(d["username"], d["password"], d["full_name"], d["role"], d.get("staff_id"),
                      must_change_password=d.get("temporary_password", True))
    audit("create", "user", uid)
    return jsonify({"id": uid}), 201


def _user_or_404(uid):
    u = db.query("SELECT * FROM users WHERE id = ?", (uid,), one=True)
    if not u:
        raise ApiError("User not found", 404)
    return u


@bp.post("/users/<int:uid>/unlock")
@roles_required("admin")
def unlock_user(uid):
    _user_or_404(uid)
    db.execute("UPDATE users SET failed_logins = 0, locked_until = NULL WHERE id = ?", (uid,))
    audit("unlock", "user", uid)
    return jsonify({"ok": True})


@bp.post("/users/<int:uid>/reset-password")
@roles_required("admin")
def reset_password(uid):
    block_in_demo("Resetting passwords")
    u = _user_or_404(uid)
    new = str((request.get_json(silent=True) or {}).get("temporary_password", ""))
    check_password_policy(new, u["username"])
    db.execute("UPDATE users SET password_hash = ?, must_change_password = 1, password_changed_at = ?, "
               "failed_logins = 0, locked_until = NULL WHERE id = ?", (generate_password_hash(new), _iso(_now()), uid))
    revoke_tokens(uid)
    audit("password_reset", "user", uid)
    return jsonify({"ok": True})


@bp.post("/users/<int:uid>/reset-mfa")
@roles_required("admin")
def reset_mfa(uid):
    block_in_demo("Resetting two-step login")
    _user_or_404(uid)
    db.execute("UPDATE users SET mfa_enabled = 0, mfa_secret = NULL WHERE id = ?", (uid,))
    revoke_tokens(uid)
    audit("mfa_reset", "user", uid)
    return jsonify({"ok": True})


@bp.post("/users/<int:uid>/deactivate")
@roles_required("admin")
def deactivate_user(uid):
    block_in_demo("Deactivating users")
    if uid == g.user["id"]:
        raise ApiError("You cannot deactivate your own account", 409)
    _user_or_404(uid)
    db.execute("UPDATE users SET active = 0 WHERE id = ?", (uid,))
    revoke_tokens(uid)
    audit("deactivate", "user", uid)
    return jsonify({"ok": True})


@bp.get("/audit")
@roles_required("admin")
def audit_log():
    limit = min(int(request.args.get("limit", 100)), 1000)
    params, where = [], []
    for field in ("entity", "entity_id", "username", "action"):
        if request.args.get(field):
            where.append(f"{field} = ?")
            params.append(request.args[field])
    sql = "SELECT * FROM audit_log" + (" WHERE " + " AND ".join(where) if where else "")
    return jsonify(db.query(sql + " ORDER BY id DESC LIMIT ?", (*params, limit)))

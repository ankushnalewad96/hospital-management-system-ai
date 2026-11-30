"""Token authentication, role-based access control and audit logging."""
import secrets
from datetime import datetime, timedelta, timezone
from functools import wraps

from flask import Blueprint, current_app, g, jsonify, request
from werkzeug.security import check_password_hash, generate_password_hash

from . import db

bp = Blueprint("auth", __name__, url_prefix="/api/auth")

ALL_ROLES = ("admin", "doctor", "nurse", "receptionist", "pharmacist", "billing")
CLINICAL = ("admin", "doctor", "nurse")
FRONT_DESK = ("admin", "doctor", "nurse", "receptionist")


class ApiError(Exception):
    def __init__(self, message, status=400, details=None):
        super().__init__(message)
        self.message, self.status, self.details = message, status, details


def _now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def create_user(username, password, full_name, role, staff_id=None):
    return db.insert("users", {
        "username": username,
        "password_hash": generate_password_hash(password),
        "full_name": full_name,
        "role": role,
        "staff_id": staff_id,
    })


def issue_token(user_id):
    token = secrets.token_urlsafe(32)
    expires = _now() + timedelta(hours=current_app.config["TOKEN_TTL_HOURS"])
    db.insert("auth_tokens", {"token": token, "user_id": user_id, "expires_at": expires.isoformat()})
    return token, expires


def _load_user_from_request():
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer "):
        return None
    token = header[7:].strip()
    row = db.query(
        "SELECT u.*, t.expires_at FROM auth_tokens t JOIN users u ON u.id = t.user_id WHERE t.token = ?",
        (token,), one=True,
    )
    if not row or not row["active"] or row["expires_at"] < _now().isoformat():
        return None
    row.pop("password_hash", None)
    return row


def roles_required(*roles):
    """Decorator: require a valid bearer token whose role is in `roles` (admin always allowed)."""
    allowed = set(roles or ALL_ROLES) | {"admin"}

    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            user = _load_user_from_request()
            if not user:
                raise ApiError("Authentication required", 401)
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
    })


@bp.post("/login")
def login():
    data = request.get_json(silent=True) or {}
    user = db.query("SELECT * FROM users WHERE username = ?", (data.get("username", ""),), one=True)
    if not user or not user["active"] or not check_password_hash(user["password_hash"], data.get("password", "")):
        audit("login_failed", "user", detail=data.get("username"), user={"username": data.get("username")})
        raise ApiError("Invalid username or password", 401)
    token, expires = issue_token(user["id"])
    audit("login", "user", user["id"], user=user)
    return jsonify({
        "token": token,
        "expires_at": expires.isoformat() + "Z",
        "user": {"id": user["id"], "username": user["username"], "full_name": user["full_name"], "role": user["role"]},
    })


@bp.post("/logout")
@roles_required()
def logout():
    token = request.headers["Authorization"][7:].strip()
    db.execute("DELETE FROM auth_tokens WHERE token = ?", (token,))
    return jsonify({"ok": True})


@bp.get("/me")
@roles_required()
def me():
    return jsonify(g.user)


@bp.post("/users")
@roles_required("admin")
def add_user():
    d = request.get_json(silent=True) or {}
    missing = [k for k in ("username", "password", "full_name", "role") if not d.get(k)]
    if missing:
        raise ApiError("Missing fields", 422, {"missing": missing})
    if d["role"] not in ALL_ROLES:
        raise ApiError("Invalid role", 422, {"allowed": ALL_ROLES})
    if len(d["password"]) < 10:
        raise ApiError("Password must be at least 10 characters", 422)
    if db.query("SELECT id FROM users WHERE username = ?", (d["username"],), one=True):
        raise ApiError("Username already exists", 409)
    uid = create_user(d["username"], d["password"], d["full_name"], d["role"], d.get("staff_id"))
    audit("create", "user", uid)
    return jsonify({"id": uid}), 201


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

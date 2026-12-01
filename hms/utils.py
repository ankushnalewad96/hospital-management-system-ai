"""Shared request helpers."""
from datetime import datetime

from flask import request

from .auth import ApiError


def body():
    return request.get_json(silent=True) or {}


def require(data, *fields):
    missing = [f for f in fields if data.get(f) in (None, "")]
    if missing:
        raise ApiError("Missing required fields", 422, {"missing": missing})


def pick(data, allowed):
    return {k: data[k] for k in allowed if k in data}


def parse_dt(value, field="datetime"):
    try:
        return datetime.fromisoformat(str(value).replace("Z", ""))
    except (TypeError, ValueError):
        raise ApiError(f"Invalid {field}; use ISO 8601 e.g. 2026-12-01T10:00", 422)


def paginate():
    try:
        limit = max(1, min(int(request.args.get("limit", 50)), 500))
        offset = max(0, int(request.args.get("offset", 0)))
    except ValueError:
        raise ApiError("limit/offset must be integers", 422)
    return limit, offset


def get_or_404(table, row_id, label=None):
    from . import db
    row = db.query(f"SELECT * FROM {table} WHERE id = ?", (row_id,), one=True)
    if not row:
        raise ApiError(f"{label or table.rstrip('s').title()} not found", 404)
    return row


def filter_value(name):
    """Query-string filter value; *_id filters are integers (PostgreSQL will not compare int to text)."""
    v = request.args[name]
    if name.endswith("_id"):
        try:
            return int(v)
        except ValueError:
            raise ApiError(f"{name} must be an integer", 422)
    return v

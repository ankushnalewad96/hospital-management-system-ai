"""AI-powered Hospital Management System (UAE edition)."""
import logging

from flask import Flask, jsonify, render_template, request
from werkzeug.exceptions import HTTPException

from . import db
from .auth import ApiError
from .config import Config

__version__ = "1.4.0"
DEMO_USERS = {"AE": ["dr.ahmed", "nurse.fatima", "reception", "pharmacy", "billing", "lab"],
              "IN": ["dr.sharma", "nurse.anjali", "reception", "pharmacy", "billing", "lab"]}
log = logging.getLogger(__name__)


def create_app(config_object=None, **overrides):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object(config_object or Config)
    app.config.update(overrides)
    app.json.ensure_ascii = False  # keep Arabic/Hindi readable in JSON
    app.json.sort_keys = False
    from . import market
    mkt = market.apply_defaults(app.config)
    market.use_local_time(app.config)

    from .cli import production_problems, register as register_cli
    if app.config["ENV"] == "production":
        errors = [m for level, m in production_problems(app.config) if level == "ERROR"]
        if errors:
            raise RuntimeError("Refusing to start in production:\n - " + "\n - ".join(errors))
        for level, m in production_problems(app.config):
            log.warning(m)

    db.configure(app)

    from .api import ai, appointments, beds, billing, ipd, lab, patients, pharmacy, printing, queue, staff
    from .auth import bp as auth_bp
    from .integrations import whatsapp
    for bp in (auth_bp, patients.bp, staff.bp, appointments.bp, billing.bp, pharmacy.bp, beds.bp, ipd.bp, queue.bp, lab.bp, printing.bp, ai.bp,
               whatsapp.webhook_bp, whatsapp.api_bp):
        app.register_blueprint(bp)
    register_cli(app)

    @app.errorhandler(ApiError)
    def _api_error(e):
        payload = {"error": e.message}
        if e.details:
            payload["details"] = e.details
        return jsonify(payload), e.status

    @app.errorhandler(HTTPException)
    def _http_error(e):
        if request.path.startswith("/api/"):
            return jsonify({"error": e.description or e.name}), e.code
        return e

    @app.after_request
    def _security_headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        resp.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        if app.config["ENV"] == "production":
            resp.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        if request.path.startswith("/api/"):
            resp.headers.setdefault("Cache-Control", "no-store")
        return resp

    def page_context():
        return {"facility": app.config["FACILITY_NAME"], "demo": app.config["DEMO_MODE"], "version": __version__, "market": {
            "code": mkt.code, "currency": mkt.currency, "locale": mkt.locale, "languages": list(mkt.languages),
            "id_field": mkt.id_field, "id_label": mkt.id_label, "tax_name": mkt.tax_name,
            "emergency": mkt.emergency, "phone_hint": "05X XXX XXXX" if mkt.code == "AE" else "98XXX XXXXX"},
            "demo_users": DEMO_USERS.get(mkt.code, DEMO_USERS["AE"])}

    @app.get("/")
    def index():
        return render_template("dashboard.html", **page_context())

    @app.get("/chat")
    def chat():
        return render_template("chat.html", **page_context())

    @app.get("/api/health")
    def health():
        return jsonify({"status": "ok", "version": __version__, "facility": app.config["FACILITY_NAME"],
                        "regulator": app.config["REGULATOR"], "market": mkt.code, "currency": mkt.currency,
                        "database": db.dialect().name,
                        "demo_mode": app.config["DEMO_MODE"]})

    with app.app_context():
        if app.config["AUTO_MIGRATE"]:
            db.migrate()
        elif db.schema_version() < db.latest_version():
            raise RuntimeError("Database schema is out of date: run `flask --app run migrate`")
        if app.config.get("SEED_DEMO_DATA"):
            from .seed import seed_if_empty
            seed_if_empty()

    return app

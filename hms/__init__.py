"""AI-powered Hospital Management System (UAE edition)."""
import logging

from flask import Flask, jsonify, render_template, request
from werkzeug.exceptions import HTTPException

from . import db
from .auth import ApiError
from .config import Config

__version__ = "1.1.0"
log = logging.getLogger(__name__)


def create_app(config_object=None, **overrides):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object(config_object or Config)
    app.config.update(overrides)
    app.json.ensure_ascii = False  # keep Arabic readable in JSON
    app.json.sort_keys = False

    from .cli import production_problems, register as register_cli
    if app.config["ENV"] == "production":
        errors = [m for level, m in production_problems(app.config) if level == "ERROR"]
        if errors:
            raise RuntimeError("Refusing to start in production:\n - " + "\n - ".join(errors))
        for level, m in production_problems(app.config):
            log.warning(m)

    db.configure(app)

    from .api import ai, appointments, beds, billing, patients, pharmacy, staff
    from .auth import bp as auth_bp
    from .integrations import whatsapp
    for bp in (auth_bp, patients.bp, staff.bp, appointments.bp, billing.bp, pharmacy.bp, beds.bp, ai.bp,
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

    @app.get("/")
    def index():
        return render_template("dashboard.html", facility=app.config["FACILITY_NAME"], demo=app.config["DEMO_MODE"])

    @app.get("/chat")
    def chat():
        return render_template("chat.html", facility=app.config["FACILITY_NAME"], demo=app.config["DEMO_MODE"])

    @app.get("/api/health")
    def health():
        return jsonify({"status": "ok", "version": __version__, "facility": app.config["FACILITY_NAME"],
                        "regulator": app.config["REGULATOR"], "database": db.dialect().name,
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

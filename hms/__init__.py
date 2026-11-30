"""AI-powered Hospital Management System (UAE edition)."""
from flask import Flask, jsonify, render_template, request
from werkzeug.exceptions import HTTPException

from . import db
from .auth import ApiError
from .config import Config

__version__ = "1.0.0"


def create_app(config_object=None, **overrides):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object(config_object or Config)
    app.config.update(overrides)
    app.json.ensure_ascii = False  # keep Arabic readable in JSON
    app.json.sort_keys = False

    db.configure(app)

    from .api import ai, appointments, beds, billing, patients, pharmacy, staff
    from .auth import bp as auth_bp
    for bp in (auth_bp, patients.bp, staff.bp, appointments.bp, billing.bp, pharmacy.bp, beds.bp, ai.bp):
        app.register_blueprint(bp)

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
        if request.path.startswith("/api/"):
            resp.headers.setdefault("Cache-Control", "no-store")
        return resp

    @app.get("/")
    def index():
        return render_template("dashboard.html", facility=app.config["FACILITY_NAME"])

    @app.get("/chat")
    def chat():
        return render_template("chat.html", facility=app.config["FACILITY_NAME"])

    @app.get("/api/health")
    def health():
        return jsonify({"status": "ok", "version": __version__, "facility": app.config["FACILITY_NAME"],
                        "regulator": app.config["REGULATOR"]})

    with app.app_context():
        db.init_db()
        if app.config.get("SEED_DEMO_DATA"):
            from .seed import seed_if_empty
            seed_if_empty()

    return app

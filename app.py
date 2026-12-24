"""Starting point of the MIMS Attendance & Marks Portal.

Run with:  python app.py      then open http://127.0.0.1:5000
"""
import json
import secrets

from flask import Flask, abort, flash, redirect, render_template, request, session, url_for
from werkzeug.middleware.proxy_fix import ProxyFix

from accounts import InstructorAccounts
from admin import admin_bp
from auth import auth_bp
from config import BASE_DIR, env_flag, load_config
from storage import ExcelStorage, StorageError
from student import student_bp


def create_app(overrides=None, *, storage=None, accounts=None, environment=None):
    """Build and configure the Flask application."""
    static_url_path = "" if (overrides or {}).get("CLOUDFLARE_WORKERS") else "/static"
    app = Flask(__name__, static_url_path=static_url_path)
    app.config.update(load_config(environment))
    app.config.update(overrides or {})   # used by the tests

    app.storage = storage if storage is not None else ExcelStorage(app.config["DATA_DIR"])
    app.accounts = accounts if accounts is not None else InstructorAccounts(app.config["DATA_DIR"])

    # Online hosts sit in front of the app; this recovers the visitor's address.
    if app.config["PRODUCTION"]:
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)

    app.register_blueprint(student_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(admin_bp)

    def csrf_token():
        """A secret value placed in every form, so other sites cannot fake it."""
        if "csrf" not in session:
            session["csrf"] = secrets.token_hex(16)
        return session["csrf"]

    @app.before_request
    def check_csrf():
        if request.method == "POST":
            sent = request.form.get("csrf_token", "")
            expected = session.get("csrf", "")
            if not expected or not secrets.compare_digest(sent.encode(), expected.encode()):
                flash("Your page had expired. Please try again.", "danger")
                return redirect(url_for("auth.login"))

    @app.after_request
    def security_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'; "
            "object-src 'none'; img-src 'self' data:; "
            "connect-src 'self' https://cdn.jsdelivr.net; "
            "style-src 'self' https://cdn.jsdelivr.net; script-src 'self' https://cdn.jsdelivr.net"
        )
        if app.config["PRODUCTION"]:
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        # Pages with marks must not be stored (e.g. "Back" after logout).
        if request.endpoint != "static":
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.context_processor
    def shared_template_values():
        """Values that every page can use (logo, instructor card, CSRF token)."""
        instructor = {
            "name": "Riaz Ijaz",
            "department": "",
            "subjects": [],
            "bio": "Creator of this independent attendance and marks portal.",
            "linkedin_url": "https://www.linkedin.com/in/riaz-ijaz-452225399/",
        }
        profile_path = BASE_DIR / "instructor.json"
        if profile_path.is_file():
            try:
                profile = json.loads(profile_path.read_text("utf-8"))
            except (OSError, ValueError):
                app.logger.warning(
                    "Could not load instructor.json; using the built-in creator profile.",
                    exc_info=True,
                )
            else:
                if isinstance(profile, dict):
                    instructor.update(profile)
                else:
                    app.logger.warning(
                        "instructor.json must contain an object; using the built-in creator profile."
                    )
        if not instructor.get("name"):
            instructor["name"] = "Riaz Ijaz"
        if not instructor.get("bio"):
            instructor["bio"] = (
                "Creator of this independent attendance and marks portal."
            )
        has_logo = app.config.get("CLOUDFLARE_WORKERS") or (
            BASE_DIR / "static" / "images" / "mims_logo.png"
        ).exists()
        logo = "images/mims_logo.png" if has_logo else "images/mims_logo_placeholder.svg"
        return {"csrf_token": csrf_token, "instructor": instructor, "logo_file": logo}

    @app.template_filter("num")
    def format_number(value):
        """Show 8.0 as 8 but keep 7.5 as 7.5."""
        return "" if value is None else f"{value:.2f}".rstrip("0").rstrip(".")

    @app.errorhandler(StorageError)
    def storage_problem(error):
        """Any friendly data error becomes a red toast on the previous page."""
        if request.method == "POST":
            flash(str(error), "danger")
            return redirect(request.referrer or url_for("admin.dashboard"))
        return render_template("error.html", message=str(error)), 400

    @app.errorhandler(413)
    def too_large(_error):
        return render_template("error.html", message="That file is larger than 5 MB."), 413

    @app.errorhandler(404)
    def not_found(_error):
        return render_template("error.html", message="That page was not found."), 404

    return app


if __name__ == "__main__":
    create_app().run(host="127.0.0.1", port=5000, debug=env_flag("FLASK_DEBUG"))

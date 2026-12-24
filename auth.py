"""Admin login, logout and the decorator that protects admin pages."""
import time
from functools import wraps

from flask import (Blueprint, abort, current_app, flash, redirect, render_template,
                   request, session, url_for)
from werkzeug.security import check_password_hash

auth_bp = Blueprint("auth", __name__)

MAX_TRIES = 5
LOCK_SECONDS = 300
failed_logins = {}   # visitor address -> list of times of wrong passwords


def admin_required(view):
    """Require an active owner or instructor login."""
    @wraps(view)
    def wrapper(*args, **kwargs):
        role = session.get("role")
        valid = session.get("is_admin") and role in ("owner", "instructor")
        if role == "instructor":
            valid = valid and current_app.accounts.is_active(
                session.get("instructor_id"), session.get("auth_version"))
        if not valid:
            session.clear()
            flash("Please log in as the teacher first.", "warning")
            return redirect(url_for("auth.login"))
        return view(*args, **kwargs)
    return wrapper


def owner_required(view):
    """Require the configured portal owner account."""
    @wraps(view)
    def wrapper(*args, **kwargs):
        if session.get("role") != "owner":
            abort(403)
        return view(*args, **kwargs)
    return wrapper


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if session.get("is_admin"):
        if session.get("role") == "owner" or (
                session.get("role") == "instructor"
                and current_app.accounts.is_active(
                    session.get("instructor_id"), session.get("auth_version"))):
            return redirect(url_for("admin.dashboard"))
        session.clear()

    if request.method == "POST":
        address = request.remote_addr or "?"
        now = time.time()
        recent = [t for t in failed_logins.get(address, []) if now - t < LOCK_SECONDS]
        if len(recent) >= MAX_TRIES:
            flash("Too many wrong attempts. Wait 5 minutes and try again.", "danger")
            return render_template("login.html"), 429

        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        if username.casefold() == current_app.config["ADMIN_USERNAME"].casefold():
            authenticated = check_password_hash(current_app.config["ADMIN_PASSWORD_HASH"], password)
            account = None
        else:
            account = current_app.accounts.authenticate(
                username, password, current_app.config["ADMIN_PASSWORD_HASH"])
            authenticated = account is not None

        if authenticated:
            failed_logins.pop(address, None)
            session.clear()
            session.permanent = True
            session["is_admin"] = True
            session["role"] = "owner" if account is None else "instructor"
            if account:
                session["instructor_id"] = account["id"]
                session["username"] = account["username"]
                session["auth_version"] = account["auth_version"]
            flash("Welcome! You are logged in.", "success")
            return redirect(url_for("admin.dashboard"))

        failed_logins[address] = recent + [now]
        flash("Wrong username or password.", "danger")

    return render_template("login.html")


@auth_bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("student.home"))

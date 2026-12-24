"""All settings are read here, from environment variables (.env locally)."""
import os
import math
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv
from werkzeug.security import generate_password_hash

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")   # does nothing if there is no .env file


def env_flag(name, default=False, values=None):
    """Turn text such as "true" into the Python value True."""
    values = os.environ if values is None else values
    return str(values.get(name, default)).strip().lower() in {"1", "true", "yes"}


def env_percentage(name, default, values=None):
    values = os.environ if values is None else values
    try:
        value = float(values.get(name, str(default)))
    except ValueError:
        raise RuntimeError(f"{name} must be a number from 0 to 100.") from None
    if not math.isfinite(value) or not 0 <= value <= 100:
        raise RuntimeError(f"{name} must be a number from 0 to 100.")
    return value


def load_config(values=None):
    """Return settings from the process environment or a supplied binding map."""
    values = os.environ if values is None else values
    production = env_flag("PRODUCTION", values=values)
    password = values.get("ADMIN_PASSWORD", "")
    password_hash = values.get("ADMIN_PASSWORD_HASH", "")
    secret = values.get("SECRET_KEY", "")

    # Stop early with a clear message instead of running unsafely.
    if not password_hash and len(password) < 16:
        raise RuntimeError("ADMIN_PASSWORD must be at least 16 characters. Set a unique password in .env.")
    if len(secret) < 32:
        raise RuntimeError("SECRET_KEY must be at least 32 characters. Set a persistent random key in .env.")
    return {
        "ADMIN_USERNAME": values.get("ADMIN_USERNAME", "Riaz Ijaz"),
        # Only the hash is kept in the app, never the plain password.
        "ADMIN_PASSWORD_HASH": password_hash or generate_password_hash(password),
        "SECRET_KEY": secret,
        "DATA_DIR": Path(values.get("DATA_DIR") or BASE_DIR / "data"),
        "APP_TIMEZONE": values.get("APP_TIMEZONE") or "Asia/Karachi",
        "PRODUCTION": production,
        "ATTENDANCE_RECOGNITION_PERCENT": env_percentage(
            "ATTENDANCE_RECOGNITION_PERCENT", 70, values),
        "MARKS_RECOGNITION_PERCENT": env_percentage(
            "MARKS_RECOGNITION_PERCENT", 60, values),
        "SESSION_COOKIE_HTTPONLY": True,      # JavaScript cannot read the cookie
        "SESSION_COOKIE_SAMESITE": "Lax",     # not sent by other websites' forms
        "SESSION_COOKIE_SECURE": production,  # HTTPS only when online
        "PERMANENT_SESSION_LIFETIME": timedelta(hours=8),
        "MAX_CONTENT_LENGTH": 5 * 1024 * 1024,  # refuse uploads over 5 MB
        "MAX_FORM_PARTS": 3000,               # the import screen has many fields
    }

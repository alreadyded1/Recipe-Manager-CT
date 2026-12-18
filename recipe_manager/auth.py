"""Single shared-login authentication, CSRF protection, and settings routes."""

from __future__ import annotations

import hmac
import secrets
import time
from collections import defaultdict, deque
from urllib.parse import urlparse

from flask import (
    Blueprint,
    Flask,
    abort,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

from . import db

bp = Blueprint("auth", __name__)

PUBLIC_ENDPOINTS = {
    "auth.login",
    "auth.setup",
    "main.health",
    "static",
}

STATE_CHANGING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}

# Per-IP sliding window of failed login timestamps (monotonic seconds).
_failed_logins: dict[str, deque[float]] = defaultdict(deque)


def reset_rate_limits() -> None:
    """Clear in-memory failed login counters (useful for tests)."""
    _failed_logins.clear()


def _client_ip() -> str:
    return request.remote_addr or "unknown"


def _is_rate_limited(ip: str) -> bool:
    if not current_app.config.get("LOGIN_RATE_LIMIT_ENABLED", True):
        return False
    window = current_app.config.get("LOGIN_WINDOW_SECONDS", 300)
    max_attempts = current_app.config.get("LOGIN_MAX_ATTEMPTS", 10)
    now = time.monotonic()
    attempts = _failed_logins[ip]
    while attempts and now - attempts[0] > window:
        attempts.popleft()
    return len(attempts) >= max_attempts


def _record_failed_login(ip: str) -> None:
    if not current_app.config.get("LOGIN_RATE_LIMIT_ENABLED", True):
        return
    _failed_logins[ip].append(time.monotonic())


def _clear_failed_logins(ip: str) -> None:
    _failed_logins.pop(ip, None)


def password_is_configured() -> bool:
    return db.get_setting("password_hash") is not None


def set_shared_password(plain_password: str) -> None:
    db.set_setting("password_hash", generate_password_hash(plain_password))


def verify_shared_password(plain_password: str) -> bool:
    stored_hash = db.get_setting("password_hash")
    if not stored_hash:
        return False
    return check_password_hash(stored_hash, plain_password)


def is_authenticated() -> bool:
    return bool(session.get("authenticated"))


def get_csrf_token() -> str:
    token = session.get("csrf_token")
    if not token:
        token = secrets.token_hex(32)
        session["csrf_token"] = token
    return token


def _submitted_csrf_token() -> str:
    header_token = request.headers.get("X-CSRF-Token")
    if header_token:
        return header_token
    if request.is_json:
        payload = request.get_json(silent=True) or {}
        if isinstance(payload, dict) and isinstance(payload.get("csrf_token"), str):
            return payload["csrf_token"]
    return request.form.get("csrf_token", "")


def _is_api_request() -> bool:
    return request.path.startswith("/api/")


def safe_next_url(target: str | None) -> str:
    """Allow only relative local redirect paths to prevent open redirects."""
    if not target:
        return url_for("recipes.recipes_list")
    parsed = urlparse(target)
    if parsed.scheme or parsed.netloc:
        return url_for("recipes.recipes_list")
    if not target.startswith("/") or target.startswith("//"):
        return url_for("recipes.recipes_list")
    return target


def _enforce_security() -> object | None:
    endpoint = request.endpoint

    if endpoint in ("main.health", "static"):
        return None

    # Validate CSRF token on all state-changing requests.
    if (
        current_app.config.get("CSRF_ENABLED", True)
        and request.method in STATE_CHANGING_METHODS
    ):
        expected = session.get("csrf_token", "")
        submitted = _submitted_csrf_token()
        if not expected or not submitted or not hmac.compare_digest(expected, submitted):
            if _is_api_request():
                return jsonify({"ok": False, "error": "Invalid or missing CSRF token"}), 400
            abort(400, description="Invalid or missing CSRF token.")

    # Force first-run password setup before anything else.
    if not password_is_configured():
        if endpoint == "auth.setup":
            return None
        if _is_api_request():
            return jsonify({"ok": False, "error": "Initial password setup required"}), 503
        return redirect(url_for("auth.setup"))

    # Block access to /setup once a password already exists.
    if endpoint == "auth.setup":
        return redirect(url_for("auth.login"))

    if endpoint in PUBLIC_ENDPOINTS:
        return None

    if not is_authenticated():
        if _is_api_request():
            return jsonify({"ok": False, "error": "Authentication required"}), 401
        return redirect(url_for("auth.login", next=request.full_path.rstrip("?")))

    return None


def init_app(app: Flask) -> None:
    app.before_request(_enforce_security)


@bp.route("/setup", methods=["GET", "POST"])
def setup():
    min_len = current_app.config.get("MIN_PASSWORD_LENGTH", 8)
    error = None

    if request.method == "POST":
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")

        if len(password) < min_len:
            error = f"Password must be at least {min_len} characters long."
        elif password != confirm:
            error = "Passwords do not match."
        else:
            set_shared_password(password)
            session.clear()
            session["authenticated"] = True
            session["csrf_token"] = secrets.token_hex(32)
            session.permanent = True
            flash("Shared password set. Welcome to Recipe Manager!", "success")
            return redirect(url_for("recipes.recipes_list"))

    return render_template("auth_setup.html", error=error, min_len=min_len)


@bp.route("/login", methods=["GET", "POST"])
def login():
    if is_authenticated():
        return redirect(url_for("recipes.recipes_list"))

    error = None
    next_url = request.args.get("next") or request.form.get("next") or ""

    if request.method == "POST":
        ip = _client_ip()
        if _is_rate_limited(ip):
            error = "Too many failed login attempts. Please wait a few minutes and try again."
            return render_template("login.html", error=error, next_url=next_url), 429

        password = request.form.get("password", "")
        remember = request.form.get("remember") == "1"

        if verify_shared_password(password):
            _clear_failed_logins(ip)
            session.clear()
            session["authenticated"] = True
            session["csrf_token"] = secrets.token_hex(32)
            session.permanent = remember
            return redirect(safe_next_url(next_url))

        _record_failed_login(ip)
        error = "Incorrect password."

    return render_template("login.html", error=error, next_url=next_url)


@bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been signed out.", "info")
    return redirect(url_for("auth.login"))


@bp.route("/settings", methods=["GET", "POST"])
def settings():
    min_len = current_app.config.get("MIN_PASSWORD_LENGTH", 8)

    if request.method == "POST":
        current_pw = request.form.get("current_password", "")
        new_pw = request.form.get("new_password", "")
        confirm_pw = request.form.get("confirm_password", "")

        if not verify_shared_password(current_pw):
            flash("Current password is incorrect.", "error")
        elif len(new_pw) < min_len:
            flash(f"New password must be at least {min_len} characters long.", "error")
        elif new_pw != confirm_pw:
            flash("New passwords do not match.", "error")
        else:
            set_shared_password(new_pw)
            session["csrf_token"] = secrets.token_hex(32)
            flash("Password updated successfully.", "success")
            return redirect(url_for("auth.settings"))

    conn = db.get_db()
    stats = {
        "ingredients": conn.execute("SELECT COUNT(*) FROM ingredients").fetchone()[0],
        "recipes": conn.execute("SELECT COUNT(*) FROM recipes").fetchone()[0],
        "pantry_items": conn.execute("SELECT COUNT(*) FROM pantry_items").fetchone()[0],
        "baking_plans": conn.execute("SELECT COUNT(*) FROM baking_plans").fetchone()[0],
        "schema_version": db.get_setting("schema_version", "unknown"),
    }
    return render_template("settings.html", min_len=min_len, stats=stats)

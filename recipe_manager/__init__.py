"""Recipe Manager Flask application factory."""

from __future__ import annotations

import os
import secrets
from datetime import timedelta
from pathlib import Path
from typing import Any

from flask import Flask
from werkzeug.security import generate_password_hash

from . import auth, baking_plans, db, ingredients, pantry, recipes, routes

APP_VERSION = "1.0.0"


def _load_or_create_secret_key(instance_path: Path) -> str:
    """Return SECRET_KEY from environment or persist a generated key in instance/."""
    env_key = os.environ.get("RM_SECRET_KEY") or os.environ.get("SECRET_KEY")
    if env_key:
        return env_key

    instance_path.mkdir(parents=True, exist_ok=True)
    key_file = instance_path / ".secret_key"
    if key_file.exists():
        stored = key_file.read_text(encoding="utf-8").strip()
        if stored:
            return stored

    generated = secrets.token_hex(32)
    key_file.write_text(generated, encoding="utf-8")
    try:
        os.chmod(key_file, 0o600)
    except OSError:
        pass
    return generated


def _seed_initial_password_if_configured(app: Flask) -> None:
    """Optionally seed the shared login password from RM_INITIAL_PASSWORD on first boot."""
    initial_pw = app.config.get("INITIAL_PASSWORD")
    if not initial_pw:
        return
    with app.app_context():
        if db.get_setting("password_hash") is None:
            db.set_setting("password_hash", generate_password_hash(initial_pw))


def create_app(test_config: dict[str, Any] | None = None) -> Flask:
    """Create and configure the Recipe Manager Flask application."""
    root_dir = Path(__file__).resolve().parent.parent
    instance_dir = Path(os.environ.get("RM_INSTANCE_DIR", str(root_dir / "instance")))

    app = Flask(
        __name__,
        template_folder=str(root_dir / "templates"),
        static_folder=str(root_dir / "static"),
        instance_path=str(instance_dir),
        instance_relative_config=True,
    )

    default_db = os.environ.get("RM_DATABASE", str(instance_dir / "recipes.db"))
    secure_cookies = os.environ.get("RM_SECURE_COOKIES", "0") == "1"

    app.config.from_mapping(
        APP_VERSION=APP_VERSION,
        DATABASE=default_db,
        SECRET_KEY=_load_or_create_secret_key(instance_dir),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=secure_cookies,
        PERMANENT_SESSION_LIFETIME=timedelta(days=30),
        CSRF_ENABLED=True,
        LOGIN_RATE_LIMIT_ENABLED=True,
        LOGIN_MAX_ATTEMPTS=10,
        LOGIN_WINDOW_SECONDS=300,
        MIN_PASSWORD_LENGTH=8,
        INITIAL_PASSWORD=os.environ.get("RM_INITIAL_PASSWORD", ""),
    )

    if test_config:
        app.config.update(test_config)

    db.init_app(app)
    _seed_initial_password_if_configured(app)

    auth.init_app(app)
    app.register_blueprint(auth.bp)
    app.register_blueprint(ingredients.bp)
    app.register_blueprint(recipes.bp)
    app.register_blueprint(pantry.bp)
    app.register_blueprint(baking_plans.bp)
    app.register_blueprint(routes.bp)

    @app.cli.command("cleanup-plans")
    def cleanup_plans_command() -> None:
        """Delete expired baking plans."""
        removed = baking_plans.cleanup_expired_plans(db.get_db())
        print(f"Removed {removed} expired baking plan(s).")

    @app.context_processor
    def inject_globals() -> dict[str, Any]:
        return {
            "app_version": app.config["APP_VERSION"],
            "csrf_token": auth.get_csrf_token,
            "is_authenticated": auth.is_authenticated(),
        }

    return app

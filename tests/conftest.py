"""Shared pytest fixtures for Recipe Manager."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from recipe_manager import create_app
from recipe_manager.auth import reset_rate_limits


@pytest.fixture()
def app(tmp_path: Path):
    """Create a fresh isolated Flask app with its own SQLite database."""
    reset_rate_limits()
    db_file = tmp_path / "test_recipes.db"
    flask_app = create_app(
        {
            "TESTING": True,
            "DATABASE": str(db_file),
            "SECRET_KEY": "test-secret-key-fixed",
            "LOGIN_RATE_LIMIT_ENABLED": False,
        }
    )
    yield flask_app
    reset_rate_limits()


@pytest.fixture()
def client(app):
    return app.test_client()


def extract_csrf(response_data: bytes) -> str:
    """Extract the CSRF token from a rendered HTML page's meta tag or hidden input."""
    html = response_data.decode("utf-8")
    meta = re.search(r'<meta name="csrf-token" content="([^"]+)"', html)
    if meta:
        return meta.group(1)
    hidden = re.search(r'name="csrf_token" value="([^"]+)"', html)
    if hidden:
        return hidden.group(1)
    raise AssertionError("No CSRF token found in response HTML")


@pytest.fixture()
def authed_client(app):
    """Return a test client that has completed setup and is logged in."""
    test_client = app.test_client()
    resp = test_client.get("/setup")
    token = extract_csrf(resp.data)
    post = test_client.post(
        "/setup",
        data={
            "csrf_token": token,
            "password": "test-password-123",
            "confirm_password": "test-password-123",
        },
        follow_redirects=False,
    )
    assert post.status_code == 302
    return test_client

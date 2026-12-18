"""Tests for first-run setup, shared login, CSRF, settings, and route protection."""

from __future__ import annotations

from pathlib import Path

from recipe_manager import create_app, db
from recipe_manager.auth import reset_rate_limits
from tests.conftest import extract_csrf


def test_health_endpoint_is_public_before_setup(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.get_json() == {"ok": True, "status": "healthy"}


def test_unconfigured_app_redirects_to_setup(client):
    resp = client.get("/recipes", follow_redirects=False)
    assert resp.status_code == 302
    assert resp.headers["Location"].endswith("/setup")

    api_resp = client.get("/api/ingredients")
    assert api_resp.status_code == 503
    assert api_resp.get_json()["ok"] is False


def test_first_run_setup_validation_and_lockout(app, client):
    setup_page = client.get("/setup")
    assert setup_page.status_code == 200
    token = extract_csrf(setup_page.data)

    # Too short
    resp = client.post(
        "/setup",
        data={"csrf_token": token, "password": "short", "confirm_password": "short"},
    )
    assert resp.status_code == 200
    assert b"at least 8 characters" in resp.data

    # Mismatch
    resp = client.post(
        "/setup",
        data={
            "csrf_token": token,
            "password": "valid-password-1",
            "confirm_password": "valid-password-2",
        },
    )
    assert resp.status_code == 200
    assert b"do not match" in resp.data

    # Valid setup logs the user in and stores a hash, not plaintext
    resp = client.post(
        "/setup",
        data={
            "csrf_token": token,
            "password": "my-strong-password",
            "confirm_password": "my-strong-password",
        },
        follow_redirects=False,
    )
    assert resp.status_code == 302
    assert resp.headers["Location"].endswith("/recipes")

    with app.app_context():
        stored = db.get_setting("password_hash")
        assert stored is not None
        assert stored != "my-strong-password"
        assert "my-strong-password" not in stored

    # Setup page can no longer be used once configured
    revisit = client.get("/setup", follow_redirects=False)
    assert revisit.status_code == 302
    assert revisit.headers["Location"].endswith("/login")


def test_initial_password_env_seeds_without_setup(tmp_path: Path):
    reset_rate_limits()
    seeded_app = create_app(
        {
            "TESTING": True,
            "DATABASE": str(tmp_path / "seeded.db"),
            "SECRET_KEY": "seeded-secret",
            "INITIAL_PASSWORD": "seeded-password-99",
            "LOGIN_RATE_LIMIT_ENABLED": False,
        }
    )
    c = seeded_app.test_client()

    # Should go straight to /login, not /setup
    resp = c.get("/recipes", follow_redirects=False)
    assert resp.status_code == 302
    assert "/login" in resp.headers["Location"]

    login_page = c.get("/login")
    token = extract_csrf(login_page.data)
    post = c.post(
        "/login",
        data={"csrf_token": token, "password": "seeded-password-99"},
        follow_redirects=False,
    )
    assert post.status_code == 302
    assert post.headers["Location"].endswith("/recipes")


def test_login_logout_and_open_redirect_protection(app, authed_client):
    # Logout first
    page = authed_client.get("/recipes")
    token = extract_csrf(page.data)
    logout_resp = authed_client.post("/logout", data={"csrf_token": token}, follow_redirects=False)
    assert logout_resp.status_code == 302
    assert logout_resp.headers["Location"].endswith("/login")

    # Protected routes now require auth
    assert authed_client.get("/pantry", follow_redirects=False).status_code == 302
    api_resp = authed_client.get("/api/ingredients")
    assert api_resp.status_code == 401

    # Wrong password rejected
    login_page = authed_client.get("/login?next=/pantry")
    token = extract_csrf(login_page.data)
    bad = authed_client.post(
        "/login",
        data={"csrf_token": token, "password": "wrong-password", "next": "/pantry"},
    )
    assert bad.status_code == 200
    assert b"Incorrect password" in bad.data

    # External next URL must be ignored (prevent open redirect)
    good = authed_client.post(
        "/login",
        data={
            "csrf_token": token,
            "password": "test-password-123",
            "next": "https://evil.example/phish",
        },
        follow_redirects=False,
    )
    assert good.status_code == 302
    assert good.headers["Location"].endswith("/recipes")


def test_csrf_is_enforced_on_mutations(authed_client):
    resp = authed_client.post("/logout", data={})
    assert resp.status_code == 400

    api_resp = authed_client.post("/api/ingredients", json={"name": "Flour"})
    assert api_resp.status_code == 400
    assert api_resp.get_json()["ok"] is False


def test_change_password_in_settings(authed_client):
    settings_page = authed_client.get("/settings")
    assert settings_page.status_code == 200
    token = extract_csrf(settings_page.data)

    # Wrong current password
    bad = authed_client.post(
        "/settings",
        data={
            "csrf_token": token,
            "current_password": "wrong-password",
            "new_password": "brand-new-password",
            "confirm_password": "brand-new-password",
        },
    )
    assert bad.status_code == 200
    assert b"Current password is incorrect" in bad.data

    # Valid update
    ok = authed_client.post(
        "/settings",
        data={
            "csrf_token": token,
            "current_password": "test-password-123",
            "new_password": "brand-new-password",
            "confirm_password": "brand-new-password",
        },
        follow_redirects=True,
    )
    assert ok.status_code == 200
    assert b"Password updated successfully" in ok.data

    # Sign out and verify new password works while old does not
    token = extract_csrf(ok.data)
    authed_client.post("/logout", data={"csrf_token": token})

    login_page = authed_client.get("/login")
    token = extract_csrf(login_page.data)

    old_try = authed_client.post(
        "/login", data={"csrf_token": token, "password": "test-password-123"}
    )
    assert b"Incorrect password" in old_try.data

    new_try = authed_client.post(
        "/login",
        data={"csrf_token": token, "password": "brand-new-password"},
        follow_redirects=False,
    )
    assert new_try.status_code == 302
    assert new_try.headers["Location"].endswith("/recipes")


def test_login_rate_limiting(tmp_path: Path):
    reset_rate_limits()
    rl_app = create_app(
        {
            "TESTING": True,
            "DATABASE": str(tmp_path / "rl.db"),
            "SECRET_KEY": "rl-secret",
            "INITIAL_PASSWORD": "correct-password-1",
            "LOGIN_RATE_LIMIT_ENABLED": True,
            "LOGIN_MAX_ATTEMPTS": 3,
            "LOGIN_WINDOW_SECONDS": 300,
        }
    )
    c = rl_app.test_client()
    token = extract_csrf(c.get("/login").data)

    for _ in range(3):
        resp = c.post("/login", data={"csrf_token": token, "password": "wrong"})
        assert resp.status_code == 200

    blocked = c.post("/login", data={"csrf_token": token, "password": "correct-password-1"})
    assert blocked.status_code == 429
    reset_rate_limits()


def test_all_navigation_shell_routes_render(authed_client):
    for path in ("/recipes", "/recipes/new", "/ingredients", "/pantry", "/baking-plan", "/settings"):
        resp = authed_client.get(path)
        assert resp.status_code == 200, f"Expected 200 for {path}, got {resp.status_code}"

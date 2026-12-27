from datetime import UTC, datetime, timedelta

import jwt
from sqlalchemy import text

from app.api.auth import COOKIE
from app.core.cache import rate_limit
from app.core.config import get_settings
from app.core.errors import TooManyRequests
from app.db.session import get_engine

API = "/api/v1"


def test_register_login_and_me(account, anonymous):
    r = anonymous.post(
        f"{API}/auth/login", json={"email": account.email.upper(), "password": account.password}
    )
    assert r.status_code == 200
    me = anonymous.get(
        f"{API}/auth/me", headers={"Authorization": f"Bearer {r.json()['access_token']}"}
    )
    assert me.json()["email"] == account.email


def test_password_is_hashed(account):
    with get_engine().connect() as conn:
        stored = conn.scalar(
            text("SELECT password_hash FROM users WHERE id = :i"), {"i": account.id}
        )
    assert stored.startswith("$argon2id$")


def test_duplicate_email_and_weak_password(account, anonymous):
    body = {"email": account.email, "name": "x", "password": "long enough password"}
    assert anonymous.post(f"{API}/auth/register", json=body).status_code == 409
    body = {"email": "new@example.com", "name": "x", "password": "short"}
    assert anonymous.post(f"{API}/auth/register", json=body).status_code == 422


def test_wrong_password_and_unknown_account_look_the_same(account, anonymous):
    a = anonymous.post(f"{API}/auth/login", json={"email": account.email, "password": "nope"})
    b = anonymous.post(f"{API}/auth/login", json={"email": "no@example.com", "password": "nope"})
    assert a.status_code == b.status_code == 401
    assert a.json() == b.json()


def test_protected_routes_reject_bad_tokens(anonymous, account):
    assert anonymous.get(f"{API}/auth/me").status_code == 401
    secret = get_settings().jwt_secret.get_secret_value()
    good = {"sub": account.id, "ver": 0, "typ": "access"}
    expired = jwt.encode({**good, "exp": datetime.now(UTC) - timedelta(seconds=1)}, secret, "HS256")
    forged = jwt.encode({**good, "exp": datetime.now(UTC) + timedelta(hours=1)}, "x" * 40, "HS256")
    unsigned = jwt.encode({**good, "exp": datetime.now(UTC) + timedelta(hours=1)}, None, "none")
    for token in (expired, forged, unsigned, "garbage"):
        r = anonymous.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert r.status_code == 401


def test_refresh_rotates_and_reuse_revokes_family(account):
    first = account.http.cookies[COOKIE]
    assert account.post("/auth/refresh").status_code == 200
    second = account.http.cookies[COOKIE]
    assert second != first
    # Age the first token past the grace period, then replay it.
    with get_engine().begin() as conn:
        conn.execute(
            text(
                "UPDATE refresh_tokens SET revoked_at = now() - interval '1 minute' "
                "WHERE user_id = :i AND revoked_at IS NOT NULL"
            ),
            {"i": account.id},
        )

    def replay(value):
        account.http.cookies.clear()
        return account.http.post(f"{API}/auth/refresh", headers={"Cookie": f"{COOKIE}={value}"})

    assert replay(first).status_code == 401
    assert replay(second).status_code == 401  # the thief's token died too


def test_refresh_cookie_is_protected(account):
    header = account.post("/auth/refresh").headers["set-cookie"].lower()
    assert "httponly" in header and "samesite=strict" in header


def test_logout_revokes_refresh(account):
    token = account.http.cookies[COOKIE]
    assert account.post("/auth/logout").status_code == 204
    r = account.http.post(f"{API}/auth/refresh", headers={"Cookie": f"{COOKIE}={token}"})
    assert r.status_code == 401


def test_password_change_signs_out_other_sessions(account):
    old_token = account.token
    body = {"current_password": "wrong", "new_password": "another good password"}
    assert account.post("/auth/password", json=body).status_code == 401
    body["current_password"] = account.password
    r = account.post("/auth/password", json=body)
    assert r.status_code == 200
    assert account.get("/auth/me").status_code == 401  # still using the old token
    account.use(r.json()["access_token"])
    assert account.get("/auth/me").status_code == 200
    assert old_token != account.token


def test_delete_account(account):
    r = account.http.request("DELETE", f"{API}/auth/me", json={"password": "wrong"})
    assert r.status_code == 401
    r = account.http.request("DELETE", f"{API}/auth/me", json={"password": account.password})
    assert r.status_code == 204
    assert account.get("/auth/me").status_code == 401


def test_rate_limit():
    for _ in range(3):
        rate_limit("unit-test", 3)
    try:
        rate_limit("unit-test", 3)
    except TooManyRequests:
        return
    raise AssertionError("limit not enforced")


def test_health(anonymous):
    assert anonymous.get(f"{API}/health").json() == {"status": "ok"}
    ready = anonymous.get(f"{API}/health/ready")
    assert ready.status_code == 200 and ready.json()["checks"]["database"] == "ok"

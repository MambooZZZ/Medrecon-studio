"""Tests for Argon2id login, 8h JWT, live-DB revocation, and 3-role RBAC."""

from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.models.user import User


def _create_user(db: Session, username: str, password: str, role: str, is_active: bool = True) -> User:
    user = User(
        username=username,
        password_hash=hash_password(password),
        role=role,
        is_active=is_active,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def _login(client: TestClient, username: str, password: str) -> str:
    resp = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == 8 * 3600
    return body["access_token"]


def test_login_and_me_and_invalid_credentials(client: TestClient, db_session: Session) -> None:
    _create_user(db_session, "alice", "StrongPass1!", "ADMIN")

    bad = client.post("/api/v1/auth/login", json={"username": "alice", "password": "wrong"})
    assert bad.status_code == 401
    assert bad.json()["code"] == "INVALID_CREDENTIALS"

    token = _login(client, "alice", "StrongPass1!")
    me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["username"] == "alice"
    assert me.json()["role"] == "ADMIN"


def test_inactive_user_and_role_change_take_effect_immediately(
    client: TestClient, db_session: Session
) -> None:
    user = _create_user(db_session, "bob", "StrongPass2!", "RESEARCHER")
    token = _login(client, "bob", "StrongPass2!")
    headers = {"Authorization": f"Bearer {token}"}

    # Downgrade role directly in DB -> immediate effect on /me and write RBAC.
    user.role = "REVIEWER"
    db_session.commit()
    me = client.get("/api/v1/auth/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["role"] == "REVIEWER"

    upload_resp = client.post(
        "/api/v1/volumes",
        headers=headers,
        files={"file": ("tiny.nii.gz", b"not-empty", "application/gzip")},
    )
    assert upload_resp.status_code == 403
    assert upload_resp.json()["code"] == "FORBIDDEN"

    # Disable account -> existing valid JWT is rejected immediately.
    user.is_active = False
    db_session.commit()
    revoked = client.get("/api/v1/auth/me", headers=headers)
    assert revoked.status_code == 401
    assert revoked.json()["code"] == "USER_INACTIVE"

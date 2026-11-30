"""
Comprehensive Unit and Integration Tests for Authentication, Roles, Workspace, and Admin Endpoints.
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.user import User, UserRole, AccountStatus
from app.core.security import create_access_token


def test_auth_registration(client: TestClient, db_session: Session):
    payload = {
        "email": "researcher_test@parallax.org",
        "password": "Password123!",
        "display_name": "Dr. Researcher",
    }
    resp = client.post("/api/v1/auth/register", json=payload)
    assert resp.status_code == 201
    data = resp.json()
    assert data["email"] == "researcher_test@parallax.org"
    assert data["role"] == "USER"
    assert data["display_name"] == "Dr. Researcher"

    # Verify duplicate email conflict
    resp_dup = client.post("/api/v1/auth/register", json=payload)
    assert resp_dup.status_code == 409


def test_auth_login_and_refresh(client: TestClient, db_session: Session):
    # Register user
    reg_payload = {
        "email": "login_test@parallax.org",
        "password": "SecurePassword123!",
        "display_name": "Login Tester",
    }
    client.post("/api/v1/auth/register", json=reg_payload)

    # Login
    login_resp = client.post(
        "/api/v1/auth/login",
        json={"email": "login_test@parallax.org", "password": "SecurePassword123!"},
    )
    assert login_resp.status_code == 200
    token_data = login_resp.json()
    assert "access_token" in token_data
    assert "refresh_token" in token_data
    assert token_data["token_type"] == "bearer"

    # Refresh
    refresh_resp = client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": token_data["refresh_token"]},
    )
    assert refresh_resp.status_code == 200
    new_token_data = refresh_resp.json()
    assert "access_token" in new_token_data
    assert new_token_data["refresh_token"] != token_data["refresh_token"]

    # Old refresh token is now rotated out (invalid)
    old_refresh_resp = client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": token_data["refresh_token"]},
    )
    assert old_refresh_resp.status_code == 401


def test_rbac_admin_protection(client: TestClient, db_session: Session):
    # Register normal user
    client.post(
        "/api/v1/auth/register",
        json={
            "email": "normal_user@parallax.org",
            "password": "NormalPassword123!",
            "display_name": "Normal User",
        },
    )
    login_resp = client.post(
        "/api/v1/auth/login",
        json={"email": "normal_user@parallax.org", "password": "NormalPassword123!"},
    )
    user_token = login_resp.json()["access_token"]

    # Normal user should be 403 Forbidden on Admin overview
    forbidden_resp = client.get(
        "/api/v1/admin/overview",
        headers={"Authorization": f"Bearer {user_token}"},
    )
    assert forbidden_resp.status_code == 403

    # Create admin user in isolated test session
    from scripts.bootstrap_admin import bootstrap_admin
    # In test DB, register or create admin directly
    admin_reg = client.post(
        "/api/v1/auth/register",
        json={
            "email": "test_admin@parallax.news",
            "password": "AdminPassword123!",
            "display_name": "Test Admin",
        },
    )
    admin_user = db_session.query(User).filter(User.email == "test_admin@parallax.news").first()
    admin_user.role = UserRole.ADMIN
    db_session.commit()

    # Admin user login
    admin_login = client.post(
        "/api/v1/auth/login",
        json={"email": "test_admin@parallax.news", "password": "AdminPassword123!"},
    )
    assert admin_login.status_code == 200
    admin_token = admin_login.json()["access_token"]

    # Admin should succeed on overview
    admin_resp = client.get(
        "/api/v1/admin/overview",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert admin_resp.status_code == 200
    assert "total_users" in admin_resp.json()


def test_user_workspace_flow(client: TestClient, db_session: Session):
    # Register & Login as normal user
    client.post(
        "/api/v1/auth/register",
        json={
            "email": "workspace_user@parallax.org",
            "password": "NormalPassword123!",
            "display_name": "Workspace User",
        },
    )
    login_resp = client.post(
        "/api/v1/auth/login",
        json={"email": "workspace_user@parallax.org", "password": "NormalPassword123!"},
    )
    assert login_resp.status_code == 200
    user_token = login_resp.json()["access_token"]
    headers = {"Authorization": f"Bearer {user_token}"}

    # Preferences
    pref_resp = client.get("/api/v1/workspace/preferences", headers=headers)
    assert pref_resp.status_code == 200

    update_pref = client.put(
        "/api/v1/workspace/preferences",
        json={"theme": "dark", "preferred_language": "en"},
        headers=headers,
    )
    assert update_pref.status_code == 200
    assert update_pref.json()["theme"] == "dark"

    # Collections
    create_coll = client.post(
        "/api/v1/workspace/collections",
        json={"name": "Defense Analysis", "description": "Articles on defense spending"},
        headers=headers,
    )
    assert create_coll.status_code == 201
    coll_id = create_coll.json()["id"]

    list_colls = client.get("/api/v1/workspace/collections", headers=headers)
    assert list_colls.status_code == 200
    assert len(list_colls.json()) >= 1

    # Feedback
    fb_resp = client.post(
        "/api/v1/workspace/feedback",
        json={"category": "general", "message": "Great intelligence tool!"},
        headers=headers,
    )
    assert fb_resp.status_code == 201
    assert fb_resp.json()["status"] == "pending"

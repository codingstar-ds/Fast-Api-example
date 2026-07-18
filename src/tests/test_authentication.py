"""
AUTHENTICATION scenario group.

Requests with missing, malformed, or expired/invalid JWT tokens are rejected
with the correct 401 responses, on both auth and notes endpoints.

The autouse ``override_auth_dependencies`` fixture in conftest.py replaces
``get_current_active_user`` with a stub so most tests run authenticated. To
exercise the *real* authentication chain here, the ``real_auth`` fixture removes
that override so ``get_current_user`` / ``get_current_active_user`` actually run
(``get_db`` stays mocked, matching the existing mocked-database approach).
"""

from datetime import timedelta

import pytest
from jose import jwt

from app.api import crud, security
from app.config import get_settings
from app.main import app

settings = get_settings()


@pytest.fixture
def real_auth(override_auth_dependencies):
    """Restore the real auth dependency chain by dropping the conftest override.

    Depends on ``override_auth_dependencies`` so it runs *after* the autouse
    override has been installed, then removes only the auth override.
    """
    from app.api.dependencies import get_current_active_user

    app.dependency_overrides.pop(get_current_active_user, None)
    yield


def _valid_token(sub="testuser"):
    return security.create_access_token(
        {"sub": sub}, expires_delta=timedelta(minutes=30)
    )


class TestNotesEndpointAuthentication:
    """JWT rejection on a protected (notes) endpoint"""

    def test_missing_token_rejected(self, test_app, real_auth):
        """No Authorization header -> 401"""
        response = test_app.get("/notes/")
        assert response.status_code == 401

    def test_malformed_scheme_rejected(self, test_app, real_auth):
        """Non-Bearer authorization scheme -> 401"""
        response = test_app.get(
            "/notes/", headers={"Authorization": "Basic dXNlcjpwYXNz"}
        )
        assert response.status_code == 401

    def test_garbage_token_rejected(self, test_app, real_auth):
        """A token that is not a valid JWT -> 401"""
        response = test_app.get(
            "/notes/", headers={"Authorization": "Bearer not-a-real-jwt"}
        )
        assert response.status_code == 401
        assert "could not validate credentials" in response.json()["detail"].lower()

    def test_token_signed_with_wrong_key_rejected(self, test_app, real_auth):
        """A JWT signed with the wrong secret -> 401"""
        bad_token = jwt.encode(
            {"sub": "testuser"}, "totally-wrong-secret", algorithm=settings.algorithm
        )
        response = test_app.get(
            "/notes/", headers={"Authorization": f"Bearer {bad_token}"}
        )
        assert response.status_code == 401
        assert "could not validate credentials" in response.json()["detail"].lower()

    def test_expired_token_rejected(self, test_app, real_auth):
        """An expired JWT -> 401"""
        expired = security.create_access_token(
            {"sub": "testuser"}, expires_delta=timedelta(minutes=-5)
        )
        response = test_app.get(
            "/notes/", headers={"Authorization": f"Bearer {expired}"}
        )
        assert response.status_code == 401
        assert "could not validate credentials" in response.json()["detail"].lower()

    def test_token_without_subject_rejected(self, test_app, real_auth):
        """A validly signed JWT that carries no `sub` claim -> 401"""
        no_sub = security.create_access_token({}, expires_delta=timedelta(minutes=30))
        response = test_app.get(
            "/notes/", headers={"Authorization": f"Bearer {no_sub}"}
        )
        assert response.status_code == 401

    def test_valid_token_unknown_user_rejected(
        self, test_app, real_auth, monkeypatch
    ):
        """A valid JWT for a user that no longer exists -> 401"""

        async def mock_get_user_by_username(session, username):
            return None

        monkeypatch.setattr(crud, "get_user_by_username", mock_get_user_by_username)

        response = test_app.get(
            "/notes/", headers={"Authorization": f"Bearer {_valid_token()}"}
        )
        assert response.status_code == 401

    def test_inactive_user_rejected(self, test_app, real_auth, monkeypatch):
        """A valid JWT for a deactivated account is rejected (400 Inactive user)"""

        async def mock_get_user_by_username(session, username):
            return {
                "id": 1,
                "username": "testuser",
                "email": "test@example.com",
                "is_active": False,
                "created_date": "2024-01-01T00:00:00",
            }

        monkeypatch.setattr(crud, "get_user_by_username", mock_get_user_by_username)

        response = test_app.get(
            "/notes/", headers={"Authorization": f"Bearer {_valid_token()}"}
        )
        assert response.status_code == 400
        assert "inactive" in response.json()["detail"].lower()

    def test_valid_token_grants_access(self, test_app, real_auth, monkeypatch):
        """Sanity check: a valid JWT for an active user is accepted (200)"""

        async def mock_get_user_by_username(session, username):
            return {
                "id": 1,
                "username": "testuser",
                "email": "test@example.com",
                "is_active": True,
                "created_date": "2024-01-01T00:00:00",
            }

        async def mock_get_notes(
            session, owner_id, skip=0, limit=10, search=None, completed=None, tag=None
        ):
            return []

        monkeypatch.setattr(crud, "get_user_by_username", mock_get_user_by_username)
        monkeypatch.setattr(crud, "get_notes", mock_get_notes)

        response = test_app.get(
            "/notes/", headers={"Authorization": f"Bearer {_valid_token()}"}
        )
        assert response.status_code == 200
        assert response.json() == []


class TestAuthEndpointAuthentication:
    """Credential rejection on the auth endpoints (401)"""

    def test_login_missing_credentials_rejected(self, test_app):
        """Login without form credentials -> 422 (validation)"""
        response = test_app.post("/auth/token", data={})
        assert response.status_code == 422

    def test_login_wrong_password_rejected(self, test_app, monkeypatch):
        """Login with a wrong password -> 401 with WWW-Authenticate header"""
        stored = {
            "id": 1,
            "username": "testuser",
            "hashed_password": security.get_password_hash("correct-password"),
        }

        async def mock_get_user(session, username):
            return stored

        monkeypatch.setattr(crud, "get_user_by_username", mock_get_user)

        response = test_app.post(
            "/auth/token",
            data={"username": "testuser", "password": "wrong-password"},
        )
        assert response.status_code == 401
        assert response.headers.get("WWW-Authenticate") == "Bearer"

    def test_login_unknown_user_rejected(self, test_app, monkeypatch):
        """Login for a non-existent user -> 401"""

        async def mock_get_user(session, username):
            return None

        monkeypatch.setattr(crud, "get_user_by_username", mock_get_user)

        response = test_app.post(
            "/auth/token", data={"username": "ghost", "password": "whatever"}
        )
        assert response.status_code == 401

    def test_register_duplicate_email_rejected(self, test_app, monkeypatch):
        """Registering with an already-used email -> 400"""

        async def mock_get_username(session, username):
            return None

        async def mock_get_email(session, email):
            return {"id": 1, "email": email}

        monkeypatch.setattr(crud, "get_user_by_username", mock_get_username)
        monkeypatch.setattr(crud, "get_user_by_email", mock_get_email)

        response = test_app.post(
            "/auth/register",
            json={
                "username": "brandnew",
                "email": "taken@example.com",
                "password": "password123",
            },
        )
        assert response.status_code == 400
        assert "email already registered" in response.json()["detail"].lower()

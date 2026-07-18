"""
FAILURE HANDLING scenario group.

When the database dependency raises errors or is unavailable, endpoints must
fail gracefully rather than crashing or leaking stack traces to the client.

NOTE (documented in the PR): the notes endpoints currently translate *any*
database failure into an HTTP 400 response (a client-error code) and embed the
raw ``str(exception)`` in the ``detail`` field. A server/database failure would
ideally surface as a 5xx and should not echo internal error text. These tests
assert the *actual, graceful* behaviour (no crash, no traceback leak) and the
discrepancy is called out in the PR description rather than fixed in app code.
"""

from datetime import datetime

import pytest
from sqlalchemy.exc import OperationalError, SQLAlchemyError

from app.api import crud
from app.db import get_db
from app.main import app


def _boom_factory(exc):
    async def _boom(*args, **kwargs):
        raise exc

    return _boom


DB_ERRORS = [
    SQLAlchemyError("connection pool exhausted"),
    OperationalError("SELECT 1", {}, Exception("could not connect to server")),
    ConnectionError("database is unavailable"),
]


def _assert_graceful(response):
    """A graceful failure: controlled JSON error, no raw traceback leaked."""
    # Must not be an unhandled 500 / server crash.
    assert response.status_code == 400
    body = response.json()
    assert "detail" in body
    # A raw Python traceback must never reach the client.
    assert "Traceback" not in response.text
    assert 'File "' not in response.text


class TestNotesFailureHandling:
    @pytest.mark.parametrize("exc", DB_ERRORS)
    def test_list_notes_db_error(self, test_app, monkeypatch, exc):
        monkeypatch.setattr(crud, "get_notes", _boom_factory(exc))
        response = test_app.get("/notes/")
        _assert_graceful(response)

    @pytest.mark.parametrize("exc", DB_ERRORS)
    def test_read_note_db_error(self, test_app, monkeypatch, exc):
        monkeypatch.setattr(crud, "get", _boom_factory(exc))
        response = test_app.get("/notes/1")
        _assert_graceful(response)

    @pytest.mark.parametrize("exc", DB_ERRORS)
    def test_create_note_db_error(self, test_app, monkeypatch, exc):
        monkeypatch.setattr(crud, "post", _boom_factory(exc))
        response = test_app.post(
            "/notes/",
            json={"title": "valid title", "description": "valid description"},
        )
        _assert_graceful(response)

    def test_update_note_db_error(self, test_app, monkeypatch, test_user):
        async def mock_get(session, id):
            return {
                "id": id,
                "title": "existing",
                "description": "existing note",
                "completed": False,
                "is_deleted": False,
                "tags": [],
                "owner_id": test_user.id,
                "created_date": datetime.now().isoformat(),
            }

        monkeypatch.setattr(crud, "get", mock_get)
        monkeypatch.setattr(
            crud, "put", _boom_factory(SQLAlchemyError("write failed"))
        )
        response = test_app.put(
            "/notes/1",
            json={"title": "new title", "description": "new description"},
        )
        _assert_graceful(response)

    def test_delete_note_db_error(self, test_app, monkeypatch, test_user):
        async def mock_get(session, id):
            return {
                "id": id,
                "title": "existing",
                "description": "existing note",
                "completed": False,
                "is_deleted": False,
                "tags": [],
                "owner_id": test_user.id,
                "created_date": datetime.now().isoformat(),
            }

        monkeypatch.setattr(crud, "get", mock_get)
        monkeypatch.setattr(
            crud, "delete_note", _boom_factory(SQLAlchemyError("delete failed"))
        )
        response = test_app.delete("/notes/1")
        _assert_graceful(response)

    def test_no_stack_trace_leaked_in_detail(self, test_app, monkeypatch):
        """The error payload must not contain a multiline Python traceback."""
        monkeypatch.setattr(
            crud, "get_notes", _boom_factory(SQLAlchemyError("secret internals"))
        )
        response = test_app.get("/notes/")
        assert response.status_code == 400
        detail = response.json()["detail"]
        assert "Traceback (most recent call last)" not in detail


class TestPingFailureHandling:
    """The health endpoint degrades gracefully when the DB is unavailable."""

    def test_ping_reports_degraded_when_db_unavailable(self, test_app):
        class FailingSession:
            async def execute(self, *args, **kwargs):
                raise OperationalError("SELECT 1", {}, Exception("db down"))

        async def override_get_db():
            yield FailingSession()

        app.dependency_overrides[get_db] = override_get_db
        try:
            response = test_app.get("/ping")
        finally:
            app.dependency_overrides.pop(get_db, None)

        assert response.status_code == 200
        assert response.json()["status"] == "degraded"

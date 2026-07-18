"""
AUTHORIZATION scenario group.

A user can never read, update, or delete a note owned by a different user.
The API must return 404/403 and must never leak the other user's data.

The authenticated user is ``test_user`` (id=1, from conftest). Each test mocks
the database so that the requested note is owned by a *different* user (id=2).
"""

from datetime import datetime

from app.api import crud

OTHER_USER_ID = 2
SECRET_TITLE = "other user's private title"
SECRET_DESCRIPTION = "other user's private description"


def _other_users_note(note_id=1):
    return {
        "id": note_id,
        "title": SECRET_TITLE,
        "description": SECRET_DESCRIPTION,
        "completed": False,
        "is_deleted": False,
        "tags": ["confidential"],
        "owner_id": OTHER_USER_ID,
        "created_date": datetime.now().isoformat(),
    }


def _assert_no_data_leak(response):
    """The response must not contain the other user's note contents."""
    body = response.text
    assert SECRET_TITLE not in body
    assert SECRET_DESCRIPTION not in body
    assert str(OTHER_USER_ID) not in response.json().get("detail", "")


class TestReadAuthorization:
    def test_cannot_read_other_users_note(self, test_app, monkeypatch, test_user):
        """GET /notes/{id} for another user's note -> 404, no data leaked"""
        assert test_user.id != OTHER_USER_ID

        async def mock_get(session, id):
            return _other_users_note(id)

        monkeypatch.setattr(crud, "get", mock_get)

        response = test_app.get("/notes/1")
        assert response.status_code == 404
        assert "not found" in response.json()["detail"].lower()
        _assert_no_data_leak(response)


class TestUpdateAuthorization:
    def test_cannot_update_other_users_note(self, test_app, monkeypatch, test_user):
        """PUT /notes/{id} for another user's note -> 404 and no mutation"""
        put_called = False

        async def mock_get(session, id):
            return _other_users_note(id)

        async def mock_put(session, id, payload):
            nonlocal put_called
            put_called = True
            return id

        monkeypatch.setattr(crud, "get", mock_get)
        monkeypatch.setattr(crud, "put", mock_put)

        response = test_app.put(
            "/notes/1",
            json={"title": "hijacked title", "description": "hijacked description"},
        )
        assert response.status_code == 404
        assert "not found" in response.json()["detail"].lower()
        assert put_called is False, "must not update a note owned by another user"
        _assert_no_data_leak(response)


class TestDeleteAuthorization:
    def test_cannot_delete_other_users_note(self, test_app, monkeypatch, test_user):
        """DELETE /notes/{id} for another user's note -> 404 and no deletion"""
        delete_called = False

        async def mock_get(session, id):
            return _other_users_note(id)

        async def mock_delete_note(session, id):
            nonlocal delete_called
            delete_called = True
            return 1

        monkeypatch.setattr(crud, "get", mock_get)
        monkeypatch.setattr(crud, "delete_note", mock_delete_note)

        response = test_app.delete("/notes/1")
        assert response.status_code == 404
        assert "not found" in response.json()["detail"].lower()
        assert delete_called is False, "must not delete a note owned by another user"
        _assert_no_data_leak(response)


class TestListAuthorizationScoping:
    def test_list_is_scoped_to_current_user(self, test_app, monkeypatch, test_user):
        """GET /notes/ must query using the authenticated user's id as owner."""
        seen_owner_ids = []

        async def mock_get_notes(
            session, owner_id, skip=0, limit=10, search=None, completed=None, tag=None
        ):
            seen_owner_ids.append(owner_id)
            # Simulate a DB that only ever returns rows for the requested owner.
            return []

        monkeypatch.setattr(crud, "get_notes", mock_get_notes)

        response = test_app.get("/notes/")
        assert response.status_code == 200
        assert seen_owner_ids == [test_user.id]
        assert OTHER_USER_ID not in seen_owner_ids

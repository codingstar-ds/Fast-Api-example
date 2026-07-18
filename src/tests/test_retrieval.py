"""
RETRIEVAL scenario group.

An authenticated user can list their notes and fetch a single note by id
(GET /notes/ and GET /notes/{id}), including empty-list and not-found cases.

Follows the existing mocked-database approach: crud functions are monkeypatched
and auth/db dependencies are overridden by the autouse fixture in conftest.py.
"""

from datetime import datetime

from app.api import crud


def get_iso_date():
    """Generate current ISO format date"""
    return datetime.now().isoformat()


def _note(note_id, owner_id, **overrides):
    data = {
        "id": note_id,
        "title": f"note {note_id}",
        "description": f"description {note_id}",
        "completed": False,
        "is_deleted": False,
        "tags": [],
        "owner_id": owner_id,
        "created_date": get_iso_date(),
    }
    data.update(overrides)
    return data


class TestListNotes:
    """GET /notes/ for the authenticated user"""

    def test_list_notes_returns_owner_notes(self, test_app, monkeypatch, test_user):
        """An authenticated user gets the list of their own notes"""
        expected = [
            _note(1, test_user.id, tags=["work"]),
            _note(2, test_user.id),
        ]

        async def mock_get_notes(
            session, owner_id, skip=0, limit=10, search=None, completed=None, tag=None
        ):
            assert owner_id == test_user.id
            return expected

        monkeypatch.setattr(crud, "get_notes", mock_get_notes)

        response = test_app.get("/notes/")
        assert response.status_code == 200
        assert response.json() == expected

    def test_list_notes_empty(self, test_app, monkeypatch, test_user):
        """An authenticated user with no notes gets an empty list, not an error"""

        async def mock_get_notes(
            session, owner_id, skip=0, limit=10, search=None, completed=None, tag=None
        ):
            return []

        monkeypatch.setattr(crud, "get_notes", mock_get_notes)

        response = test_app.get("/notes/")
        assert response.status_code == 200
        assert response.json() == []


class TestFetchSingleNote:
    """GET /notes/{id} for the authenticated user"""

    def test_fetch_single_note_found(self, test_app, monkeypatch, test_user):
        """An authenticated user can fetch one of their own notes by id"""
        expected = _note(7, test_user.id, title="findable", description="fetch me")

        async def mock_get(session, id):
            assert id == 7
            return expected

        monkeypatch.setattr(crud, "get", mock_get)

        response = test_app.get("/notes/7")
        assert response.status_code == 200
        assert response.json() == expected

    def test_fetch_single_note_not_found(self, test_app, monkeypatch):
        """Fetching a note id that does not exist returns 404, not a crash"""

        async def mock_get(session, id):
            return None

        monkeypatch.setattr(crud, "get", mock_get)

        response = test_app.get("/notes/12345")
        assert response.status_code == 404
        assert "not found" in response.json()["detail"].lower()

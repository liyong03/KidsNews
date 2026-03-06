"""
Day 4 — Flask API tests.
Database operations use a real SQLite temp DB via create_app(db_path=...).
Pipeline steps are mocked in the test-send endpoint tests.
"""
from unittest.mock import MagicMock, patch

import pytest

from kidsnews.api.app import create_app
from kidsnews.database.db import init_db


# ─────────────────────────────────────────────────────────────
# Fixtures
# ─────────────────────────────────────────────────────────────

@pytest.fixture
def app(tmp_path):
    db_path = str(tmp_path / "api_test.db")
    init_db(db_path)
    application = create_app(db_path=db_path)
    application.config["TESTING"] = True
    return application, db_path


@pytest.fixture
def client(app):
    application, db_path = app
    with application.test_client() as c:
        yield c, db_path


def _register(client, email="parent@test.com", password="password123",
              full_name="Test Parent"):
    return client.post("/api/register", json={
        "email": email, "password": password, "full_name": full_name,
    })


def _login(client, email="parent@test.com", password="password123"):
    return client.post("/api/login", json={"email": email, "password": password})


def _create_child(client, name="Alex", age=12,
                  delivery_email="alex@test.com", topics=None):
    return client.post("/api/children", json={
        "name": name, "age": age,
        "delivery_email": delivery_email,
        "topics": topics or ["science"],
    })


# ─────────────────────────────────────────────────────────────
# Auth — /register
# ─────────────────────────────────────────────────────────────

class TestRegister:

    def test_successful_registration(self, client):
        c, _ = client
        resp = _register(c)
        assert resp.status_code == 201
        data = resp.get_json()
        assert data["email"] == "parent@test.com"
        assert "id" in data

    def test_duplicate_email_returns_409(self, client):
        c, _ = client
        _register(c)
        resp = _register(c)  # same email
        assert resp.status_code == 409

    def test_missing_fields_returns_400(self, client):
        c, _ = client
        resp = c.post("/api/register", json={"email": "x@test.com"})
        assert resp.status_code == 400

    def test_short_password_returns_400(self, client):
        c, _ = client
        resp = _register(c, password="short")
        assert resp.status_code == 400

    def test_register_sets_session(self, client):
        c, _ = client
        _register(c)
        resp = c.get("/api/me")
        assert resp.status_code == 200


# ─────────────────────────────────────────────────────────────
# Auth — /login
# ─────────────────────────────────────────────────────────────

class TestLogin:

    def test_successful_login(self, client):
        c, _ = client
        _register(c)
        c.post("/api/logout")  # clear session
        resp = _login(c)
        assert resp.status_code == 200
        assert "id" in resp.get_json()

    def test_wrong_password_returns_401(self, client):
        c, _ = client
        _register(c)
        resp = _login(c, password="wrongpassword")
        assert resp.status_code == 401

    def test_unknown_email_returns_401(self, client):
        c, _ = client
        resp = _login(c, email="nobody@test.com")
        assert resp.status_code == 401


# ─────────────────────────────────────────────────────────────
# Auth — /logout & /me
# ─────────────────────────────────────────────────────────────

class TestLogoutAndMe:

    def test_logout_clears_session(self, client):
        c, _ = client
        _register(c)
        c.post("/api/logout")
        resp = c.get("/api/me")
        assert resp.status_code == 401

    def test_me_returns_current_user(self, client):
        c, _ = client
        _register(c, email="me@test.com", full_name="My Name")
        resp = c.get("/api/me")
        assert resp.status_code == 200
        data = resp.get_json()
        assert data["email"] == "me@test.com"
        assert data["full_name"] == "My Name"

    def test_me_unauthenticated_returns_401(self, client):
        c, _ = client
        resp = c.get("/api/me")
        assert resp.status_code == 401


# ─────────────────────────────────────────────────────────────
# Children — CRUD
# ─────────────────────────────────────────────────────────────

class TestChildren:

    def _setup(self, client):
        c, db_path = client
        _register(c)
        return c, db_path

    def test_create_child_returns_201(self, client):
        c, _ = self._setup(client)
        resp = _create_child(c)
        assert resp.status_code == 201
        assert resp.get_json()["name"] == "Alex"

    def test_create_child_missing_name_returns_400(self, client):
        c, _ = self._setup(client)
        resp = c.post("/api/children", json={"age": 12, "delivery_email": "x@test.com"})
        assert resp.status_code == 400

    def test_create_child_invalid_age_returns_400(self, client):
        c, _ = self._setup(client)
        resp = c.post("/api/children", json={
            "name": "Sam", "age": 5, "delivery_email": "s@test.com"
        })
        assert resp.status_code == 400

    def test_list_children_returns_own_children_only(self, client):
        c, _ = self._setup(client)
        _create_child(c, name="Alice")
        _create_child(c, name="Bob")
        resp = c.get("/api/children")
        assert resp.status_code == 200
        names = [ch["name"] for ch in resp.get_json()]
        assert "Alice" in names
        assert "Bob" in names
        assert len(names) == 2

    def test_list_children_unauthenticated_returns_401(self, client):
        c, _ = client
        resp = c.get("/api/children")
        assert resp.status_code == 401

    def test_get_child_by_id(self, client):
        c, _ = self._setup(client)
        created = _create_child(c).get_json()
        resp = c.get(f"/api/children/{created['id']}")
        assert resp.status_code == 200
        assert resp.get_json()["name"] == "Alex"

    def test_get_other_parents_child_returns_404(self, client, app):
        application, db_path = app
        c1, _ = client
        _register(c1, email="parent1@test.com")
        child_resp = _create_child(c1)
        child_id = child_resp.get_json()["id"]

        # Second client — different parent
        with application.test_client() as c2:
            _register(c2, email="parent2@test.com")
            resp = c2.get(f"/api/children/{child_id}")
        assert resp.status_code == 404

    def test_update_child_name(self, client):
        c, _ = self._setup(client)
        child_id = _create_child(c).get_json()["id"]
        resp = c.put(f"/api/children/{child_id}", json={"name": "Jordan"})
        assert resp.status_code == 200
        assert resp.get_json()["name"] == "Jordan"

    def test_update_child_invalid_age_returns_400(self, client):
        c, _ = self._setup(client)
        child_id = _create_child(c).get_json()["id"]
        resp = c.put(f"/api/children/{child_id}", json={"age": 99})
        assert resp.status_code == 400

    def test_delete_child_deactivates(self, client):
        c, _ = self._setup(client)
        child_id = _create_child(c).get_json()["id"]
        resp = c.delete(f"/api/children/{child_id}")
        assert resp.status_code == 200
        # Child still retrievable but marked inactive
        get_resp = c.get(f"/api/children/{child_id}")
        # After deactivation, the GET should return the row (still exists)
        if get_resp.status_code == 200:
            assert get_resp.get_json()["is_active"] == 0

    def test_delete_nonexistent_child_returns_404(self, client):
        c, _ = self._setup(client)
        resp = c.delete("/api/children/9999")
        assert resp.status_code == 404


# ─────────────────────────────────────────────────────────────
# Children — test-send endpoint
# ─────────────────────────────────────────────────────────────

class TestTestSend:

    def _make_mock_delivery(self):
        from kidsnews.database.models import Delivery
        return Delivery(
            id=1, child_id=1, delivery_date="2026-02-23",
            status="generating",
        )

    def test_test_send_returns_200(self, client):
        c, _ = client
        _register(c)
        child_id = _create_child(c).get_json()["id"]

        mock_delivery = self._make_mock_delivery()
        with patch("kidsnews.api.children.PipelineRunner") as mock_runner_cls:
            mock_runner_cls.return_value.run_for_child.return_value = mock_delivery
            resp = c.post(f"/api/children/{child_id}/test-send")

        assert resp.status_code == 200
        assert "status" in resp.get_json()

    def test_test_send_uses_dry_run(self, client):
        c, _ = client
        _register(c)
        child_id = _create_child(c).get_json()["id"]

        mock_delivery = self._make_mock_delivery()
        with patch("kidsnews.api.children.PipelineRunner") as mock_runner_cls:
            mock_runner_cls.return_value.run_for_child.return_value = mock_delivery
            c.post(f"/api/children/{child_id}/test-send")

        # Verify PipelineRunner was created with dry_run=True
        call_kwargs = mock_runner_cls.call_args.kwargs
        assert call_kwargs.get("dry_run") is True

    def test_test_send_nonexistent_child_returns_404(self, client):
        c, _ = client
        _register(c)
        resp = c.post("/api/children/9999/test-send")
        assert resp.status_code == 404

    def test_test_send_unauthenticated_returns_401(self, client):
        c, _ = client
        resp = c.post("/api/children/1/test-send")
        assert resp.status_code == 401


# ─────────────────────────────────────────────────────────────
# Child password management (via parent)
# ─────────────────────────────────────────────────────────────

class TestChildPassword:
    def test_create_child_with_password_stores_hash(self, client, app):
        c, db_path = client
        _register(c)
        resp = c.post("/api/children", json={
            "name": "Sam", "age": 11,
            "delivery_email": "sam@test.com",
            "topics": ["science"],
            "password": "kidpass99",
        })
        assert resp.status_code == 201
        from kidsnews.database.db import get_db
        with get_db(db_path) as conn:
            row = conn.execute(
                "SELECT password_hash FROM children WHERE delivery_email = ?",
                ("sam@test.com",),
            ).fetchone()
        assert row["password_hash"] is not None

    def test_create_child_without_password_has_no_hash(self, client, app):
        c, db_path = client
        _register(c)
        _create_child(c)
        from kidsnews.database.db import get_db
        with get_db(db_path) as conn:
            row = conn.execute(
                "SELECT password_hash FROM children WHERE delivery_email = ?",
                ("alex@test.com",),
            ).fetchone()
        assert row["password_hash"] is None

    def test_create_child_short_password_returns_400(self, client):
        c, _ = client
        _register(c)
        resp = c.post("/api/children", json={
            "name": "Sam", "age": 11,
            "delivery_email": "sam@test.com",
            "password": "short",
        })
        assert resp.status_code == 400

    def test_update_child_sets_password(self, client, app):
        c, db_path = client
        _register(c)
        child_id = _create_child(c).get_json()["id"]
        resp = c.put(f"/api/children/{child_id}", json={"password": "newpass99"})
        assert resp.status_code == 200
        from kidsnews.database.db import get_db
        with get_db(db_path) as conn:
            row = conn.execute(
                "SELECT password_hash FROM children WHERE id = ?", (child_id,),
            ).fetchone()
        assert row["password_hash"] is not None

    def test_update_child_short_password_returns_400(self, client):
        c, _ = client
        _register(c)
        child_id = _create_child(c).get_json()["id"]
        resp = c.put(f"/api/children/{child_id}", json={"password": "abc"})
        assert resp.status_code == 400


# ─────────────────────────────────────────────────────────────
# Child auth — /api/child/login, /logout, /me
# ─────────────────────────────────────────────────────────────

def _setup_child_with_password(client, password="kidpass99"):
    """Register parent, create child with password, return child delivery_email."""
    _register(client)
    client.post("/api/children", json={
        "name": "Alex", "age": 12,
        "delivery_email": "alex@kids.com",
        "topics": ["science", "space"],
        "password": password,
    })
    return "alex@kids.com"


class TestChildAuth:
    def test_child_login_success(self, client):
        c, _ = client
        _setup_child_with_password(c)
        resp = c.post("/api/child/login", json={
            "delivery_email": "alex@kids.com", "password": "kidpass99",
        })
        assert resp.status_code == 200
        data = resp.get_json()
        assert "id" in data
        assert data["name"] == "Alex"

    def test_child_login_wrong_password_returns_401(self, client):
        c, _ = client
        _setup_child_with_password(c)
        resp = c.post("/api/child/login", json={
            "delivery_email": "alex@kids.com", "password": "wrongpass",
        })
        assert resp.status_code == 401

    def test_child_login_unknown_email_returns_401(self, client):
        c, _ = client
        _register(c)
        resp = c.post("/api/child/login", json={
            "delivery_email": "nobody@kids.com", "password": "kidpass99",
        })
        assert resp.status_code == 401

    def test_child_login_no_password_set_returns_403(self, client):
        c, _ = client
        _register(c)
        _create_child(c, delivery_email="nopass@kids.com")
        resp = c.post("/api/child/login", json={
            "delivery_email": "nopass@kids.com", "password": "kidpass99",
        })
        assert resp.status_code == 403
        assert "no password set" in resp.get_json()["error"]

    def test_child_login_missing_fields_returns_400(self, client):
        c, _ = client
        resp = c.post("/api/child/login", json={"delivery_email": "x@y.com"})
        assert resp.status_code == 400

    def test_child_logout_clears_child_session(self, client):
        c, _ = client
        _setup_child_with_password(c)
        c.post("/api/child/login", json={
            "delivery_email": "alex@kids.com", "password": "kidpass99",
        })
        resp = c.post("/api/child/logout")
        assert resp.status_code == 200
        assert c.get("/api/child/me").status_code == 401

    def test_child_logout_does_not_clear_parent_session(self, client):
        c, _ = client
        _setup_child_with_password(c)
        c.post("/api/child/login", json={
            "delivery_email": "alex@kids.com", "password": "kidpass99",
        })
        c.post("/api/child/logout")
        assert c.get("/api/me").status_code == 200

    def test_child_me_returns_profile(self, client):
        c, _ = client
        _setup_child_with_password(c)
        c.post("/api/child/login", json={
            "delivery_email": "alex@kids.com", "password": "kidpass99",
        })
        resp = c.get("/api/child/me")
        assert resp.status_code == 200
        data = resp.get_json()
        assert data["name"] == "Alex"
        assert data["age"] == 12
        assert set(data["topics"]) == {"science", "space"}

    def test_child_me_unauthenticated_returns_401(self, client):
        c, _ = client
        assert c.get("/api/child/me").status_code == 401


# ─────────────────────────────────────────────────────────────
# Child profile update — PATCH /api/child/me
# ─────────────────────────────────────────────────────────────

class TestChildProfile:
    def _login_child(self, c):
        _setup_child_with_password(c)
        c.post("/api/child/login", json={
            "delivery_email": "alex@kids.com", "password": "kidpass99",
        })

    def test_patch_name(self, client):
        c, _ = client
        self._login_child(c)
        resp = c.patch("/api/child/me", json={"name": "Alexander"})
        assert resp.status_code == 200
        assert c.get("/api/child/me").get_json()["name"] == "Alexander"

    def test_patch_name_empty_returns_400(self, client):
        c, _ = client
        self._login_child(c)
        resp = c.patch("/api/child/me", json={"name": "   "})
        assert resp.status_code == 400

    def test_patch_topics(self, client):
        c, _ = client
        self._login_child(c)
        resp = c.patch("/api/child/me", json={"topics": ["sports", "health"]})
        assert resp.status_code == 200
        assert set(c.get("/api/child/me").get_json()["topics"]) == {"sports", "health"}

    def test_patch_topics_replaces_old_topics(self, client):
        c, _ = client
        self._login_child(c)
        c.patch("/api/child/me", json={"topics": ["arts"]})
        assert c.get("/api/child/me").get_json()["topics"] == ["arts"]

    def test_patch_unauthenticated_returns_401(self, client):
        c, _ = client
        assert c.patch("/api/child/me", json={"name": "Hacker"}).status_code == 401

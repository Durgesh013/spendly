import re
from contextlib import closing

import pytest

from database import db
from database.db import create_user, get_db, get_user_by_id

DEMO = {"email": "demo@spendly.com", "password": "demo123"}
BLANK_ERROR = "Please enter your email and password."
CREDENTIALS_ERROR = "Invalid email or password."


def sign_in(client, **changes):
    """Post the demo login with changes applied; None removes a field."""
    form = {k: v for k, v in {**DEMO, **changes}.items() if v is not None}
    return client.post("/login", data=form)


def session_data(client):
    with client.session_transaction() as client_session:
        return dict(client_session)


def assert_signed_in(client, name="Demo User"):
    page = client.get("/").text
    assert f">{name}</a>" in page
    assert 'href="/logout"' in page
    assert 'href="/login"' not in page


def assert_signed_out(client):
    page = client.get("/").text
    assert 'href="/logout"' not in page
    assert 'href="/login"' in page
    assert "Get started" in page
    assert 'class="nav-user"' not in page


def test_demo_login(client):
    response = sign_in(client)
    assert response.status_code == 302
    assert response.location == "/"
    assert list(session_data(client)) == ["user_id"]
    assert_signed_in(client)


def test_register_then_sign_in(client):
    details = {"email": "asha@example.com", "password": "s3cret-pass"}
    client.post("/register", data={"name": "Asha Rao", **details})
    assert_signed_out(client)
    assert client.post("/login", data=details).status_code == 302
    assert_signed_in(client, "Asha Rao")


def test_email_is_normalised(client):
    assert sign_in(client, email="  Demo@SPENDLY.com ").status_code == 302
    assert_signed_in(client)


@pytest.mark.parametrize(
    "changes",
    [
        {"password": "wrong-pass"},
        {"password": " demo123 "},
        {"password": "DEMO123"},
        {"email": "nobody@example.com"},
        {"email": "nobody@example.com", "password": "dummy"},
        {"email": "' OR 1=1 --"},
    ],
)
def test_bad_credentials_rejected(client, changes):
    response = sign_in(client, **changes)
    assert response.status_code == 401
    assert CREDENTIALS_ERROR in response.text
    assert session_data(client) == {}
    assert_signed_out(client)


@pytest.mark.parametrize(
    "changes",
    [
        {"email": ""},
        {"email": "   "},
        {"email": None},
        {"password": ""},
        {"password": None},
    ],
)
def test_blank_fields_rejected(client, changes):
    response = sign_in(client, **changes)
    assert response.status_code == 400
    assert BLANK_ERROR in response.text
    assert session_data(client) == {}


def test_password_of_spaces_is_not_blank(client):
    create_user("Space Fan", "space@example.com", " " * 8)
    response = sign_in(client, email="space@example.com", password=" " * 8)
    assert response.status_code == 302


def test_error_refills_escaped_email_only(client):
    response = sign_in(client, email='"><b>x@example.com', password="wrong-pass")
    assert 'value="&#34;&gt;&lt;b&gt;x@example.com"' in response.text
    assert "<b>x@" not in response.text
    assert "wrong-pass" not in response.text


def test_login_discards_old_session_data(client):
    with client.session_transaction() as client_session:
        client_session["leftover"] = "x"
    sign_in(client)
    assert list(session_data(client)) == ["user_id"]


def test_failed_login_keeps_current_session(client):
    sign_in(client)
    assert sign_in(client, password="wrong-pass").status_code == 401
    assert_signed_in(client)


@pytest.mark.parametrize("path", ["/", "/terms", "/privacy", "/profile"])
def test_navbar_shows_user_on_every_page(client, path):
    sign_in(client)
    page = client.get(path).text
    assert re.search(
        r'<a href="/profile" class="nav-user"[^>]*>Demo User</a>', page
    )
    assert "Sign out" in page
    assert "Get started" not in page


def test_name_is_escaped_in_navbar(client):
    create_user("<b>Eve</b>", "eve@example.com", "s3cret-pass")
    sign_in(client, email="eve@example.com", password="s3cret-pass")
    page = client.get("/").text
    assert "&lt;b&gt;Eve&lt;/b&gt;" in page
    assert "<b>Eve" not in page


@pytest.mark.parametrize("path", ["/login", "/login?registered=1", "/register"])
def test_auth_pages_redirect_when_signed_in(client, path):
    sign_in(client)
    response = client.get(path)
    assert response.status_code == 302
    assert response.location == "/"


def test_signed_in_user_cannot_register(client):
    sign_in(client)
    form = {"name": "New", "email": "new@example.com", "password": "s3cret-pass"}
    response = client.post("/register", data=form)
    assert response.status_code == 302
    assert response.location == "/"
    with closing(get_db()) as conn:
        assert conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 1


@pytest.mark.parametrize("path", ["/login", "/register"])
def test_auth_pages_are_not_cached(client, path):
    assert client.get(path).headers["Cache-Control"] == "no-store"
    sign_in(client)
    assert client.get(path).headers["Cache-Control"] == "no-store"


def test_head_login_still_works(client):
    assert client.head("/login").status_code == 200


def test_landing_page_content(client):
    page = client.get("/").text
    for text in ("Start tracking free", "Create free account", 'id="how-open"'):
        assert text in page

    sign_in(client)
    page = client.get("/").text
    assert 'id="how-open"' in page
    assert 'href="/register"' not in page
    assert 'href="/login"' not in page
    assert "Ready to take control?" not in page


def test_logout(client):
    sign_in(client)
    response = client.get("/logout")
    assert response.status_code == 302
    assert response.location == "/"
    assert session_data(client) == {}
    assert_signed_out(client)


def test_logout_when_signed_out(client):
    response = client.get("/logout")
    assert response.status_code == 302
    assert response.location == "/"


def test_deleted_user_is_signed_out(client):
    # Not the demo user: linked expenses prevent deleting that one.
    user_id = create_user("Temp", "temp@example.com", "s3cret-pass")
    sign_in(client, email="temp@example.com", password="s3cret-pass")
    assert_signed_in(client, "Temp")

    with closing(get_db()) as conn, conn:
        conn.execute("DELETE FROM users WHERE id = ?", (user_id,))

    assert_signed_out(client)
    assert client.get("/login").status_code == 200


def test_unknown_email_still_checks_one_hash(client, monkeypatch):
    checked = []

    def spy(password_hash, password):
        checked.append(password_hash)
        return True

    monkeypatch.setattr(db, "check_password_hash", spy)
    assert sign_in(client, email="nobody@example.com").status_code == 401
    assert checked == [db.DUMMY_PASSWORD_HASH]


def test_session_cookie_flags(client):
    cookie = sign_in(client).headers["Set-Cookie"]
    assert "HttpOnly" in cookie
    assert "SameSite=Lax" in cookie


def test_get_user_by_id(app):
    user_id = create_user("Asha Rao", "asha@example.com", "s3cret-pass")
    assert dict(get_user_by_id(user_id)) == {
        "id": user_id,
        "name": "Asha Rao",
        "email": "asha@example.com",
    }
    assert get_user_by_id(user_id + 1) is None

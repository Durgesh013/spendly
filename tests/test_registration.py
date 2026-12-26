import sqlite3
from contextlib import closing

import pytest
from werkzeug.security import check_password_hash

from database.db import create_user, get_db

VALID = {"name": "Asha Rao", "email": "asha.rao@example.com", "password": "s3cret-pass"}
SUCCESS_MESSAGE = "Account created. Please sign in."
NAME_ERROR = "Please enter your full name."
EMAIL_ERROR = "Please enter a valid email address."
PASSWORD_ERROR = "Password must be at least 8 characters."
DUPLICATE_ERROR = "This email is already registered."


def fetch_all(sql, params=()):
    with closing(get_db()) as conn:
        return [tuple(row) for row in conn.execute(sql, params)]


def user_count():
    return fetch_all("SELECT COUNT(*) FROM users")[0][0]


def form_with(**changes):
    """Return the valid form with changes applied; None removes a field."""
    return {k: v for k, v in {**VALID, **changes}.items() if v is not None}


def assert_rejected(client, form, status, message):
    before = user_count()
    response = client.post("/register", data=form)
    assert response.status_code == status
    assert message in response.text
    assert user_count() == before
    return response


def test_get_shows_form(client):
    response = client.get("/register")
    assert response.status_code == 200
    assert 'action="/register"' in response.text
    assert 'minlength="8"' in response.text
    for field in VALID:
        assert f'name="{field}"' in response.text
    assert "auth-error" not in response.text


def test_success_redirects_to_login_with_message(client):
    response = client.post("/register", data=VALID)
    assert response.status_code == 302
    assert response.location == "/login?registered=1"
    assert SUCCESS_MESSAGE in client.get(response.location).text


def test_login_opened_directly_has_no_message(client):
    response = client.get("/login")
    assert response.status_code == 200
    assert SUCCESS_MESSAGE not in response.text


def test_stored_row_is_normalised_and_hashed(client):
    client.post(
        "/register", data=form_with(name="  Asha Rao ", email=" Asha.Rao@Example.COM ")
    )
    rows = fetch_all(
        "SELECT name, password_hash FROM users WHERE email = ?", (VALID["email"],)
    )
    assert len(rows) == 1
    name, password_hash = rows[0]
    assert name == "Asha Rao"
    assert password_hash != VALID["password"]
    assert check_password_hash(password_hash, VALID["password"])


@pytest.mark.parametrize("email", ["asha.rao@example.com", "ASHA.Rao@Example.com"])
def test_duplicate_email_rejected(client, email):
    client.post("/register", data=VALID)
    assert_rejected(client, form_with(email=email), 409, DUPLICATE_ERROR)


@pytest.mark.parametrize("name", ["", "   ", None])
def test_blank_name_rejected(client, name):
    assert_rejected(client, form_with(name=name), 400, NAME_ERROR)


@pytest.mark.parametrize(
    "email",
    [
        "",
        None,
        "a",
        "a@b",
        "@b.com",
        "a@.com",
        "a@b..com",
        "a@b.com.",
        "a@@b.com",
        "a b@c.com",
    ],
)
def test_invalid_email_rejected(client, email):
    assert_rejected(client, form_with(email=email), 400, EMAIL_ERROR)


def test_subdomain_and_plus_email_accepted(client):
    form = form_with(email="first.last+tag@mail.example.co.in")
    assert client.post("/register", data=form).status_code == 302


@pytest.mark.parametrize("password", ["", None, "1234567"])
def test_short_password_rejected(client, password):
    assert_rejected(client, form_with(password=password), 400, PASSWORD_ERROR)


@pytest.mark.parametrize("password", ["12345678", " " * 8])
def test_eight_character_password_accepted_untrimmed(client, password):
    assert (
        client.post("/register", data=form_with(password=password)).status_code == 302
    )
    stored = fetch_all(
        "SELECT password_hash FROM users WHERE email = ?", (VALID["email"],)
    )
    assert check_password_hash(stored[0][0], password)


@pytest.mark.parametrize(
    ("changes", "status", "message"),
    [
        ({"password": "short-1"}, 400, PASSWORD_ERROR),
        ({"email": "demo@spendly.com"}, 409, DUPLICATE_ERROR),
    ],
)
def test_error_refills_name_and_email_only(client, changes, status, message):
    form = form_with(**changes)
    response = assert_rejected(client, form, status, message)
    assert f'value="{form["name"]}"' in response.text
    assert f'value="{form["email"]}"' in response.text
    assert form["password"] not in response.text


def test_refilled_name_is_escaped(client):
    form = form_with(name='"><script>alert(1)</script>', email="bad")
    response = assert_rejected(client, form, 400, EMAIL_ERROR)
    assert "<script>alert(1)" not in response.text


def test_name_error_comes_first(client):
    form = {"name": "", "email": "bad", "password": "x"}
    response = assert_rejected(client, form, 400, NAME_ERROR)
    assert EMAIL_ERROR not in response.text
    assert PASSWORD_ERROR not in response.text


def test_demo_data_unchanged(client):
    demo_user = "SELECT * FROM users WHERE email = ?"
    expenses = "SELECT * FROM expenses ORDER BY id"
    before = fetch_all(demo_user, ("demo@spendly.com",)), fetch_all(expenses)
    assert all(before)
    assert client.post("/register", data=VALID).status_code == 302
    assert (fetch_all(demo_user, ("demo@spendly.com",)), fetch_all(expenses)) == before


def test_create_user_returns_id_and_raises_on_duplicate(app):
    user_id = create_user(**VALID)
    assert fetch_all("SELECT email FROM users WHERE id = ?", (user_id,)) == [
        (VALID["email"],)
    ]
    with pytest.raises(sqlite3.IntegrityError):
        create_user(**VALID)

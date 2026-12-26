import re
from contextlib import closing
from datetime import date

import pytest

from database.db import CATEGORIES, SAMPLE_EXPENSES, create_user, get_db

VALID = {
    "amount": "250.50",
    "category": "Food",
    "date": "2026-01-15",
    "description": "Lunch",
}
AMOUNT_ERROR = (
    "Please enter an amount between ₹0.01 and ₹99,999,999.99, "
    "with up to 2 decimal places."
)
CATEGORY_ERROR = "Please choose a category."
DATE_ERROR = "Please enter a valid date."
DESCRIPTION_ERROR = "Description must be 200 characters or fewer."
SUCCESS = '<p class="auth-success" role="status">Expense added.</p>'
RANGE_ERROR = (
    '<p class="filter-error" role="alert">Start date must be before end date.</p>'
)


@pytest.fixture
def asha_id(app):
    """A user with no expenses."""
    return create_user("Asha Rao", "asha@example.com", "s3cret-pass")


@pytest.fixture
def asha_client(client, asha_id):
    sign_in_as(client, asha_id)
    return client


def sign_in_as(client, user_id):
    with client.session_transaction() as client_session:
        client_session["user_id"] = user_id


def form_with(**changes):
    """Return the valid form with changes applied; None removes a field."""
    return {k: v for k, v in {**VALID, **changes}.items() if v is not None}


def add(client, **changes):
    return client.post("/expenses/add", data=form_with(**changes))


def expenses_of(user_id):
    with closing(get_db()) as conn:
        rows = conn.execute(
            "SELECT amount, category, date, description FROM expenses "
            "WHERE user_id = ? ORDER BY id",
            (user_id,),
        ).fetchall()
    return [tuple(row) for row in rows]


def expense_count():
    with closing(get_db()) as conn:
        return conn.execute("SELECT COUNT(*) FROM expenses").fetchone()[0]


def assert_rejected(client, message, **changes):
    before = expense_count()
    response = add(client, **changes)
    assert response.status_code == 400
    assert f'<div class="auth-error" role="alert">{message}</div>' in response.text
    assert expense_count() == before
    return response


# ------------------------------------------------------------------ #
# Access                                                              #
# ------------------------------------------------------------------ #


@pytest.mark.parametrize("user_id", [None, 999999], ids=["signed out", "deleted"])
@pytest.mark.parametrize("method", ["GET", "POST"])
def test_login_is_required(client, method, user_id):
    if user_id is not None:
        sign_in_as(client, user_id)
    before = expense_count()
    response = client.open("/expenses/add", method=method, data=VALID)
    assert response.status_code == 302
    assert response.location == "/login"
    assert expense_count() == before


# ------------------------------------------------------------------ #
# Form                                                                #
# ------------------------------------------------------------------ #


def test_form_defaults_to_today(asha_client):
    response = asha_client.get("/expenses/add")
    assert response.status_code == 200
    assert f'value="{date.today().isoformat()}"' in response.text
    assert 'role="alert"' not in response.text


def test_form_offers_every_category_in_order(asha_client):
    page = asha_client.get("/expenses/add").text
    assert re.findall(r'<option value="([^"]*)"', page) == ["", *CATEGORIES]


@pytest.mark.parametrize("field", ["amount", "category", "date", "description"])
def test_every_field_has_a_label(asha_client, field):
    page = asha_client.get("/expenses/add").text
    assert f'<label for="{field}">' in page
    assert re.search(rf'<(input|select)[^>]* id="{field}" name="{field}"', page)


def test_form_has_no_inline_styles_or_hex_colours(asha_client):
    page = asha_client.get("/expenses/add").text
    assert "style=" not in page
    assert "<style" not in page
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", page)


# ------------------------------------------------------------------ #
# Saving                                                              #
# ------------------------------------------------------------------ #


def test_valid_expense_is_saved(asha_client, asha_id):
    response = add(asha_client)
    assert response.status_code == 302
    assert response.location == "/profile"
    assert expenses_of(asha_id) == [(250.5, "Food", "2026-01-15", "Lunch")]


def test_user_id_in_the_form_is_ignored(asha_client, asha_id):
    other_id = create_user("Ravi", "ravi@example.com", "s3cret-pass")
    add(asha_client, user_id=str(other_id))
    assert len(expenses_of(asha_id)) == 1
    assert expenses_of(other_id) == []


def test_expense_appears_throughout_the_profile(asha_client):
    add(asha_client, amount="1234.5", category="Health", date=date.today().isoformat())
    page = asha_client.get("/profile").text
    assert '<dd class="stat-value">₹1,234.50</dd>' in page
    assert '<dd class="stat-value">1</dd>' in page
    assert '<dd class="stat-value">Health</dd>' in page
    assert '<td role="cell" class="cell-description">Lunch</td>' in page
    assert '<span class="category-name">Health</span>' in page


def test_success_message_shows_once_and_reloading_adds_nothing(asha_client, asha_id):
    add(asha_client)
    page = asha_client.get("/profile").text
    assert page.count("Expense added.") == 1
    assert SUCCESS in page
    assert "filter-error" not in page

    assert "Expense added." not in asha_client.get("/profile").text
    assert len(expenses_of(asha_id)) == 1


def test_other_users_never_see_the_expense(asha_client):
    add(asha_client, description="Asha's secret lunch")
    assert "secret lunch" in asha_client.get("/profile").text
    sign_in_as(asha_client, create_user("Ravi", "ravi@example.com", "s3cret-pass"))
    assert "secret lunch" not in asha_client.get("/profile").text


# ------------------------------------------------------------------ #
# Validation                                                          #
# ------------------------------------------------------------------ #


@pytest.mark.parametrize(
    "amount, saved",
    [
        ("0.01", 0.01),
        (".5", 0.5),
        ("10", 10.0),
        ("10.5", 10.5),
        ("99999999.99", 99999999.99),
        (" 42 ", 42.0),
    ],
)
def test_accepted_amounts(asha_client, asha_id, amount, saved):
    assert add(asha_client, amount=amount).status_code == 302
    assert expenses_of(asha_id)[0][0] == saved


@pytest.mark.parametrize(
    "amount",
    [
        None,
        "",
        "  ",
        "0",
        "0.00",
        "-5",
        "+5",
        "abc",
        "nan",
        "inf",
        "1e5",
        "10.555",
        "100000000",
        "1,000",
        "5.",
        ".",
        "1 0",
        "१२",
        "１２",
    ],
)
def test_rejected_amounts(asha_client, amount):
    assert_rejected(asha_client, AMOUNT_ERROR, amount=amount)


@pytest.mark.parametrize("category", CATEGORIES)
def test_every_category_is_accepted(asha_client, asha_id, category):
    add(asha_client, category=category)
    assert expenses_of(asha_id)[0][1] == category


@pytest.mark.parametrize("category", [None, "", "food", "Travel"])
def test_rejected_categories(asha_client, category):
    assert_rejected(asha_client, CATEGORY_ERROR, category=category)


@pytest.mark.parametrize("day", [None, "", "2026-02-30", "15/01/2026", "tomorrow"])
def test_rejected_dates(asha_client, day):
    assert_rejected(asha_client, DATE_ERROR, date=day)


@pytest.mark.parametrize(
    "day, saved", [("2026-1-5", "2026-01-05"), ("2099-12-31", "2099-12-31")]
)
def test_dates_are_padded_and_may_be_in_the_future(asha_client, asha_id, day, saved):
    add(asha_client, date=day)
    assert expenses_of(asha_id)[0][2] == saved


def test_description_length_is_checked_after_trimming(asha_client, asha_id):
    add(asha_client, description=f"  {'x' * 200}  ")
    assert expenses_of(asha_id)[0][3] == "x" * 200
    assert_rejected(asha_client, DESCRIPTION_ERROR, description="x" * 201)


@pytest.mark.parametrize("description", [None, "", "   "])
def test_blank_description_is_stored_as_null(asha_client, asha_id, description):
    add(asha_client, description=description)
    assert expenses_of(asha_id)[0][3] is None
    page = asha_client.get("/profile").text
    assert '<td role="cell" class="cell-description">—</td>' in page


def test_first_error_wins(asha_client):
    assert_rejected(
        asha_client,
        AMOUNT_ERROR,
        amount="0",
        category="",
        date="",
        description="x" * 201,
    )


def test_submitted_values_are_kept_after_an_error(asha_client):
    page = assert_rejected(
        asha_client, AMOUNT_ERROR, amount="10.555", category="Bills"
    ).text
    assert 'value="10.555"' in page
    assert re.findall(r'<option value="([^"]*)" selected>', page) == ["Bills"]
    assert 'value="2026-01-15"' in page
    assert 'value="Lunch"' in page


def test_description_is_escaped(asha_client):
    script = "<script>alert(1)</script>"
    form = assert_rejected(asha_client, AMOUNT_ERROR, amount="0", description=script)
    assert script not in form.text

    add(asha_client, description=script)
    page = asha_client.get("/profile").text
    assert script not in page
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page


# ------------------------------------------------------------------ #
# Profile page                                                        #
# ------------------------------------------------------------------ #


def test_profile_links_to_the_form(asha_client):
    link = '<a href="/expenses/add" class="add-expense-link">Add expense</a>'
    assert link in asha_client.get("/profile").text
    add(asha_client)
    assert link in asha_client.get("/profile").text


def test_date_range_error_stays_in_the_filter_card(asha_client):
    reversed_range = "/profile?date_from=2026-02-01&date_to=2026-01-01"
    page = asha_client.get(reversed_range).text
    assert RANGE_ERROR in page
    assert "auth-success" not in page

    add(asha_client)
    page = asha_client.get(reversed_range).text
    assert page.count(SUCCESS) == 1
    assert page.count(RANGE_ERROR) == 1


def test_categories_cover_the_sample_expenses():
    assert {category for _, category, _, _ in SAMPLE_EXPENSES} <= set(CATEGORIES)


def test_every_category_has_colours(client):
    css = client.get("/static/css/profile.css").text
    for category in CATEGORIES:
        assert f".badge-{category.lower()} " in css
        assert f".bar-{category.lower()} " in css

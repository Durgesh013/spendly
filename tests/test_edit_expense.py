import re
from contextlib import closing

import pytest

import app as app_module
from database import queries
from database.db import CATEGORIES, create_expense, create_user, get_db, update_expense

SAVED = (450.0, "Food", "2026-01-15", "Groceries")
VALID = {
    "amount": "99.90",
    "category": "Bills",
    "date": "2026-02-20",
    "description": "Phone bill",
}
AMOUNT_ERROR = (
    "Please enter an amount between ₹0.01 and ₹99,999,999.99, "
    "with up to 2 decimal places."
)
CATEGORY_ERROR = "Please choose a category."
DATE_ERROR = "Please enter a valid date."
DESCRIPTION_ERROR = "Description must be 200 characters or fewer."
SUCCESS = '<p class="auth-success" role="status">Expense updated.</p>'


@pytest.fixture
def asha_id(app):
    return create_user("Asha Rao", "asha@example.com", "s3cret-pass")


@pytest.fixture
def expense_id(asha_id):
    return create_expense(asha_id, *SAVED)


@pytest.fixture
def asha_client(client, asha_id):
    sign_in_as(client, asha_id)
    return client


def sign_in_as(client, user_id):
    with client.session_transaction() as client_session:
        client_session["user_id"] = user_id


def edit(client, expense_id, **changes):
    """Submit the valid form with changes applied; None removes a field."""
    form = {k: v for k, v in {**VALID, **changes}.items() if v is not None}
    return client.post(f"/expenses/{expense_id}/edit", data=form)


def all_expenses():
    """Return every column of every expense, keyed by id."""
    with closing(get_db()) as conn:
        rows = conn.execute("SELECT * FROM expenses").fetchall()
    return {row["id"]: dict(row) for row in rows}


def assert_rejected(client, expense_id, message, **changes):
    before = all_expenses()
    response = edit(client, expense_id, **changes)
    assert response.status_code == 400
    assert f'<div class="auth-error" role="alert">{message}</div>' in response.text
    assert all_expenses() == before
    return response


# ------------------------------------------------------------------ #
# Access                                                              #
# ------------------------------------------------------------------ #


@pytest.mark.parametrize("user_id", [None, 999999], ids=["signed out", "deleted"])
@pytest.mark.parametrize("method", ["GET", "POST"])
def test_login_is_required(client, expense_id, method, user_id):
    if user_id is not None:
        sign_in_as(client, user_id)
    before = all_expenses()
    response = client.open(f"/expenses/{expense_id}/edit", method=method, data=VALID)
    assert response.status_code == 302
    assert response.location == "/login"
    assert all_expenses() == before


@pytest.mark.parametrize("method", ["GET", "POST"])
def test_other_users_expense_is_not_found(client, expense_id, method):
    sign_in_as(client, create_user("Ravi", "ravi@example.com", "s3cret-pass"))
    before = all_expenses()
    # A forged user_id must make no difference.
    owner_id = before[expense_id]["user_id"]
    response = client.open(
        f"/expenses/{expense_id}/edit?user_id={owner_id}",
        method=method,
        data={**VALID, "user_id": owner_id},
    )
    assert response.status_code == 404
    assert "Groceries" not in response.text
    assert all_expenses() == before


@pytest.mark.parametrize("missing_id", [0, 999999, 2**63, 99999999999999999999])
@pytest.mark.parametrize("method", ["GET", "POST"])
def test_missing_expense_is_not_found(asha_client, method, missing_id):
    before = all_expenses()
    response = asha_client.open(
        f"/expenses/{missing_id}/edit", method=method, data=VALID
    )
    assert response.status_code == 404
    assert all_expenses() == before


@pytest.mark.parametrize("action", ["edit", "delete"])
def test_extremely_long_id_is_not_found(asha_client, action):
    # int() raises ValueError above 4300 digits.
    assert asha_client.get(f"/expenses/{'9' * 5000}/{action}").status_code == 404


def test_expense_deleted_while_saving_is_not_found(
    asha_client, expense_id, monkeypatch
):
    def delete_then_update(*args):
        with closing(get_db()) as conn, conn:
            conn.execute("DELETE FROM expenses WHERE id = ?", (expense_id,))
        return update_expense(*args)

    monkeypatch.setattr(app_module, "update_expense", delete_then_update)
    assert edit(asha_client, expense_id).status_code == 404


def test_update_expense_checks_the_owner(expense_id, asha_id):
    before = all_expenses()
    updated = update_expense(expense_id, asha_id + 1, 1.0, "Other", "2026-01-01", None)
    assert updated is False
    assert all_expenses() == before


# ------------------------------------------------------------------ #
# Form                                                                #
# ------------------------------------------------------------------ #


def test_form_shows_saved_details(asha_client, expense_id):
    response = asha_client.get(f"/expenses/{expense_id}/edit")
    page = response.text
    assert response.status_code == 200
    assert f'action="/expenses/{expense_id}/edit"' in page
    assert 'value="450.00"' in page
    assert re.findall(r'<option value="([^"]*)" selected', page) == ["Food"]
    assert re.findall(r'<option value="([^"]*)"', page) == ["", *CATEGORIES]
    assert 'value="2026-01-15"' in page
    assert 'value="Groceries"' in page
    assert "Save changes</button>" in page
    assert '<a href="/profile">Cancel</a>' in page
    assert 'role="alert"' not in page


@pytest.mark.parametrize(
    "amount, shown",
    [(0.01, "0.01"), (10.5, "10.50"), (99999999.99, "99999999.99")],
)
def test_amount_has_two_decimal_places(asha_client, asha_id, amount, shown):
    expense_id = create_expense(asha_id, amount, "Food", "2026-01-15", None)
    page = asha_client.get(f"/expenses/{expense_id}/edit").text
    assert f'value="{shown}"' in page


def test_missing_description_is_empty(asha_client, asha_id):
    expense_id = create_expense(asha_id, 10.0, "Food", "2026-01-15", None)
    page = asha_client.get(f"/expenses/{expense_id}/edit").text
    description = re.search(r'<input[^>]*id="description"[^>]*>', page).group()
    assert 'value=""' in description
    assert "None" not in page


# ------------------------------------------------------------------ #
# Saving                                                              #
# ------------------------------------------------------------------ #


def test_saving_changes_only_the_edited_fields(asha_client, asha_id, expense_id):
    create_expense(asha_id, *SAVED)
    with closing(get_db()) as conn, conn:
        conn.execute("UPDATE expenses SET created_at = '2020-01-01 00:00:00'")
    expected = all_expenses()
    expected[expense_id].update(
        amount=99.9, category="Bills", date="2026-02-20", description="Phone bill"
    )
    response = edit(asha_client, expense_id)
    assert response.status_code == 302
    assert response.location == "/profile"
    assert all_expenses() == expected


def test_saving_without_changes(asha_client, expense_id):
    before = all_expenses()
    response = edit(
        asha_client,
        expense_id,
        amount="450.00",
        category="Food",
        date="2026-01-15",
        description="Groceries",
    )
    assert response.status_code == 302
    assert all_expenses() == before


def test_success_message_shows_once(asha_client, expense_id):
    edit(asha_client, expense_id)
    assert SUCCESS in asha_client.get("/profile").text
    assert "Expense updated." not in asha_client.get("/profile").text


@pytest.mark.parametrize("description", [None, "", "   "])
def test_cleared_description_is_stored_as_null(asha_client, expense_id, description):
    edit(asha_client, expense_id, description=description)
    assert all_expenses()[expense_id]["description"] is None
    assert 'class="cell-description">—</td>' in asha_client.get("/profile").text


def test_date_is_stored_padded(asha_client, expense_id):
    edit(asha_client, expense_id, date="2026-1-5")
    assert all_expenses()[expense_id]["date"] == "2026-01-05"


def test_profile_reflects_the_change(asha_client, asha_id, expense_id):
    create_expense(asha_id, 100.0, "Food", "2026-01-10", "Lunch")
    edit(asha_client, expense_id, amount="300")
    assert queries.get_summary_stats(asha_id) == {
        "total_spent": 400.0,
        "transaction_count": 2,
        "top_category": "Bills",
    }
    page = asha_client.get("/profile").text
    assert "₹400.00" in page
    assert ">Phone bill</td>" in page
    assert "Groceries" not in page


# ------------------------------------------------------------------ #
# Validation                                                          #
# ------------------------------------------------------------------ #


@pytest.mark.parametrize(
    "amount",
    [None, "", "0", "0.00", "-5", "abc", "nan", "inf", "1e5", "10.555", "100000000"],
)
def test_invalid_amount(asha_client, expense_id, amount):
    assert_rejected(asha_client, expense_id, AMOUNT_ERROR, amount=amount)


@pytest.mark.parametrize("category", [None, "", "food", "Travel"])
def test_invalid_category(asha_client, expense_id, category):
    assert_rejected(asha_client, expense_id, CATEGORY_ERROR, category=category)


@pytest.mark.parametrize("day", [None, "", "2026-02-30", "15/01/2026"])
def test_invalid_date(asha_client, expense_id, day):
    assert_rejected(asha_client, expense_id, DATE_ERROR, date=day)


def test_description_too_long(asha_client, expense_id):
    assert_rejected(asha_client, expense_id, DESCRIPTION_ERROR, description="x" * 201)


def test_error_keeps_what_was_typed(asha_client, expense_id):
    page = assert_rejected(asha_client, expense_id, AMOUNT_ERROR, amount="-5").text
    assert f'action="/expenses/{expense_id}/edit"' in page
    assert 'value="-5"' in page
    assert '<option value="Bills" selected>' in page
    assert 'value="2026-02-20"' in page
    assert 'value="Phone bill"' in page
    # "Groceries" alone is also the placeholder.
    assert 'value="Groceries"' not in page


# ------------------------------------------------------------------ #
# Profile links                                                       #
# ------------------------------------------------------------------ #


def test_every_transaction_links_to_its_own_form(asha_client, asha_id, expense_id):
    other_id = create_expense(asha_id, 20.0, "Transport", "2026-01-16", None)
    page = asha_client.get("/profile").text
    assert re.findall(
        r'<a href="([^"]*)" class="edit-link" aria-label="(.*?)"', page
    ) == [
        (f"/expenses/{other_id}/edit", "Edit Transport, ₹20.00, 16 Jan 2026"),
        (f"/expenses/{expense_id}/edit", "Edit Groceries, ₹450.00, 15 Jan 2026"),
    ]


def test_script_in_description_is_escaped(asha_client, expense_id):
    script = "<script>alert(1)</script>"
    edit(asha_client, expense_id, description=script)
    for url in ("/profile", f"/expenses/{expense_id}/edit"):
        page = asha_client.get(url).text
        assert script not in page
        assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page

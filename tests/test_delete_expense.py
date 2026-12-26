import re
from contextlib import closing

import pytest

import app as app_module
from database import queries
from database.db import create_expense, create_user, get_db, remove_expense

SAVED = (1800.0, "Bills", "2026-12-08", "Electricity bill")
SUCCESS = '<p class="auth-success" role="status">Expense deleted.</p>'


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


def delete(client, expense_id):
    return client.post(f"/expenses/{expense_id}/delete")


def all_expenses():
    """Return every column of every expense, keyed by id."""
    with closing(get_db()) as conn:
        rows = conn.execute("SELECT * FROM expenses").fetchall()
    return {row["id"]: dict(row) for row in rows}


# ------------------------------------------------------------------ #
# Access                                                              #
# ------------------------------------------------------------------ #


@pytest.mark.parametrize("user_id", [None, 999999], ids=["signed out", "deleted"])
@pytest.mark.parametrize("method", ["GET", "POST"])
def test_login_is_required(client, expense_id, method, user_id):
    if user_id is not None:
        sign_in_as(client, user_id)
    before = all_expenses()
    response = client.open(f"/expenses/{expense_id}/delete", method=method)
    assert response.status_code == 302
    assert response.location == "/login"
    assert all_expenses() == before


@pytest.mark.parametrize("method", ["GET", "POST"])
def test_other_users_expense_is_not_found(client, asha_id, expense_id, method):
    sign_in_as(client, create_user("Ravi", "ravi@example.com", "s3cret-pass"))
    before = all_expenses()
    # A forged user_id must make no difference.
    response = client.open(
        f"/expenses/{expense_id}/delete?user_id={asha_id}",
        method=method,
        data={"user_id": asha_id},
    )
    assert response.status_code == 404
    assert "Electricity bill" not in response.text
    assert all_expenses() == before


@pytest.mark.parametrize("missing_id", [0, 999999, 2**63, 99999999999999999999])
@pytest.mark.parametrize("method", ["GET", "POST"])
def test_missing_expense_is_not_found(asha_client, method, missing_id):
    before = all_expenses()
    response = asha_client.open(f"/expenses/{missing_id}/delete", method=method)
    assert response.status_code == 404
    assert all_expenses() == before


def test_expense_deleted_while_confirming_is_not_found(
    asha_client, expense_id, monkeypatch
):
    def delete_first(*args):
        assert remove_expense(*args) is True
        return remove_expense(*args)

    monkeypatch.setattr(app_module, "remove_expense", delete_first)
    assert delete(asha_client, expense_id).status_code == 404
    assert "Expense deleted." not in asha_client.get("/profile").text


def test_remove_expense_checks_the_owner(expense_id, asha_id):
    before = all_expenses()
    assert remove_expense(expense_id, asha_id + 1) is False
    assert all_expenses() == before


# ------------------------------------------------------------------ #
# Confirmation page                                                   #
# ------------------------------------------------------------------ #


def test_confirmation_page_shows_the_expense(asha_client, expense_id):
    response = asha_client.get(f"/expenses/{expense_id}/delete")
    page = response.text
    assert response.status_code == 200
    assert "<dd>₹1,800.00</dd>" in page
    assert "<dd>Bills</dd>" in page
    assert '<time datetime="2026-12-08">08 Dec 2026</time>' in page
    assert "<dd>Electricity bill</dd>" in page
    assert "This cannot be undone." in page
    assert '<a href="/profile">Cancel</a>' in page


def test_delete_button_submits_the_form(asha_client, expense_id):
    page = asha_client.get(f"/expenses/{expense_id}/delete").text
    # The whole tag is matched, so a disabled button would fail.
    assert re.search(
        rf'<form method="POST" action="/expenses/{expense_id}/delete">\s*'
        r'<button type="submit" class="btn-submit btn-danger">Delete expense</button>'
        r"\s*</form>",
        page,
    )


def test_opening_the_page_deletes_nothing(asha_client, expense_id):
    before = all_expenses()
    for _ in range(2):
        assert asha_client.get(f"/expenses/{expense_id}/delete").status_code == 200
    assert all_expenses() == before


def test_missing_description_is_a_dash(asha_client, asha_id):
    expense_id = create_expense(asha_id, 10.0, "Food", "2026-01-15", None)
    page = asha_client.get(f"/expenses/{expense_id}/delete").text
    assert "<dd>—</dd>" in page
    assert "None" not in page


def test_script_in_description_is_escaped(asha_client, asha_id):
    script = "<script>alert(1)</script>"
    expense_id = create_expense(asha_id, 10.0, "Food", "2026-01-15", script)
    for url in ("/profile", f"/expenses/{expense_id}/delete"):
        page = asha_client.get(url).text
        assert script not in page
        assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page


# ------------------------------------------------------------------ #
# Deleting                                                            #
# ------------------------------------------------------------------ #


def test_only_the_confirmed_expense_is_deleted(asha_client, asha_id, expense_id):
    # An identical expense, as well as the demo user's.
    create_expense(asha_id, *SAVED)
    expected = all_expenses()
    del expected[expense_id]
    response = delete(asha_client, expense_id)
    assert response.status_code == 302
    assert response.location == "/profile"
    assert all_expenses() == expected


def test_success_message_shows_once(asha_client, expense_id):
    delete(asha_client, expense_id)
    after = all_expenses()
    assert asha_client.get("/profile").text.count(SUCCESS) == 1
    assert "Expense deleted." not in asha_client.get("/profile").text
    assert all_expenses() == after


def test_profile_no_longer_includes_the_expense(asha_client, asha_id, expense_id):
    create_expense(asha_id, 100.0, "Food", "2026-01-10", "Lunch")
    delete(asha_client, expense_id)
    assert queries.get_summary_stats(asha_id) == {
        "total_spent": 100.0,
        "transaction_count": 1,
        "top_category": "Food",
    }
    assert queries.get_category_breakdown(asha_id) == [
        {"name": "Food", "amount": 100.0, "pct": 100}
    ]
    page = asha_client.get("/profile").text
    assert ">Lunch</td>" in page
    assert "Electricity bill" not in page


def test_deleting_the_only_expense(asha_client, expense_id):
    delete(asha_client, expense_id)
    response = asha_client.get("/profile")
    assert response.status_code == 200
    assert "No transactions yet." in response.text
    assert "No spending to break down yet." in response.text


def test_deleted_expense_is_not_found(asha_client, expense_id):
    delete(asha_client, expense_id)
    before = all_expenses()
    assert delete(asha_client, expense_id).status_code == 404
    for action in ("edit", "delete"):
        assert asha_client.get(f"/expenses/{expense_id}/{action}").status_code == 404
    assert all_expenses() == before


# ------------------------------------------------------------------ #
# Profile links                                                       #
# ------------------------------------------------------------------ #


def test_every_transaction_links_to_its_own_page(asha_client, asha_id, expense_id):
    other_id = create_expense(asha_id, 20.0, "Transport", "2026-12-09", None)
    page = asha_client.get("/profile").text
    assert re.findall(
        r'<a href="([^"]*)" class="delete-link" aria-label="(.*?)"', page
    ) == [
        (f"/expenses/{other_id}/delete", "Delete Transport, ₹20.00, 09 Dec 2026"),
        (
            f"/expenses/{expense_id}/delete",
            "Delete Electricity bill, ₹1,800.00, 08 Dec 2026",
        ),
    ]

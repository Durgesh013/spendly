"""The profile queries, and GET /profile with real data."""

from contextlib import closing
from datetime import date

import pytest

from database import db, queries

DEMO = {"email": "demo@spendly.com", "password": "demo123"}
ASHA = {"email": "asha@example.com", "password": "s3cret-pass"}
UNKNOWN_ID = 9999


@pytest.fixture
def demo_id(app):
    return db.authenticate_user(**DEMO)


@pytest.fixture
def asha_id(app):
    """A second user, who starts with no expenses."""
    return db.create_user("Asha Rao", **ASHA)


@pytest.fixture
def asha_client(client, asha_id):
    client.post("/login", data=ASHA)
    return client


def execute(sql, params):
    with closing(db.get_db()) as conn, conn:
        conn.execute(sql, params)


def add_expense(
    user_id, amount=100.0, category="Food", day="2026-01-15", description="Lunch"
):
    execute(
        "INSERT INTO expenses (user_id, amount, category, date, description) "
        "VALUES (?, ?, ?, ?, ?)",
        (user_id, amount, category, day, description),
    )


# ------------------------------------------------------------------ #
# get_user_by_id                                                      #
# ------------------------------------------------------------------ #


def test_user(asha_id):
    execute(
        "UPDATE users SET created_at = ? WHERE id = ?", ("2026-01-31 23:59:59", asha_id)
    )
    assert queries.get_user_by_id(asha_id) == {
        "name": "Asha Rao",
        "email": "asha@example.com",
        "member_since": "January 2026",
    }


def test_user_without_creation_date(asha_id):
    execute("UPDATE users SET created_at = NULL WHERE id = ?", (asha_id,))
    assert queries.get_user_by_id(asha_id)["member_since"] is None


@pytest.mark.parametrize("user_id", [UNKNOWN_ID, None])
def test_unknown_user(app, user_id):
    assert queries.get_user_by_id(user_id) is None


# ------------------------------------------------------------------ #
# get_summary_stats                                                   #
# ------------------------------------------------------------------ #


def test_stats_for_demo_user(demo_id):
    assert queries.get_summary_stats(demo_id) == {
        "total_spent": 6399.0,
        "transaction_count": 8,
        "top_category": "Shopping",
    }


def test_stats_without_expenses(asha_id):
    assert queries.get_summary_stats(asha_id) == {
        "total_spent": 0,
        "transaction_count": 0,
        "top_category": "—",
    }


def test_top_category_uses_totals_not_single_expenses(asha_id):
    add_expense(asha_id, 500.0, "Bills")
    add_expense(asha_id, 300.0, "Food")
    add_expense(asha_id, 300.0, "Food")
    assert queries.get_summary_stats(asha_id)["top_category"] == "Food"


def test_tied_top_category_matches_breakdown(asha_id):
    for category in ("Transport", "Bills", "Health"):
        add_expense(asha_id, 100.0, category)
    assert queries.get_summary_stats(asha_id)["top_category"] == "Bills"
    assert queries.get_category_breakdown(asha_id)[0]["name"] == "Bills"


# ------------------------------------------------------------------ #
# get_recent_transactions                                             #
# ------------------------------------------------------------------ #


def test_transactions_for_demo_user(demo_id):
    transactions = queries.get_recent_transactions(demo_id)
    assert len(transactions) == 8
    assert isinstance(transactions[0].pop("id"), int)
    assert transactions[0] == {
        "date": date.today().replace(day=27),
        "description": "Dinner out",
        "category": "Food",
        "amount": 380.0,
    }
    dates = [transaction["date"] for transaction in transactions]
    assert dates == sorted(dates, reverse=True)


def test_transactions_without_expenses(asha_id):
    assert queries.get_recent_transactions(asha_id) == []


def test_transactions_are_sorted_by_date_not_insertion_order(asha_id):
    for day in ("2026-01-15", "2026-02-01", "2025-12-31"):
        add_expense(asha_id, day=day)
    dates = [str(t["date"]) for t in queries.get_recent_transactions(asha_id)]
    assert dates == ["2026-02-01", "2026-01-15", "2025-12-31"]


def test_same_day_transactions_show_latest_added_first(asha_id):
    for description in ("first", "second", "third"):
        add_expense(asha_id, description=description)
    descriptions = [t["description"] for t in queries.get_recent_transactions(asha_id)]
    assert descriptions == ["third", "second", "first"]


def test_transactions_are_limited_but_stats_are_not(asha_id):
    for day in range(1, 13):
        add_expense(asha_id, day=f"2026-01-{day:02}")
    transactions = queries.get_recent_transactions(asha_id)
    assert [t["date"].day for t in transactions] == list(range(12, 2, -1))
    assert len(queries.get_recent_transactions(asha_id, limit=3)) == 3

    stats = queries.get_summary_stats(asha_id)
    assert stats["transaction_count"] == 12
    assert stats["total_spent"] == 1200.0
    assert queries.get_category_breakdown(asha_id)[0]["amount"] == 1200.0


# ------------------------------------------------------------------ #
# get_category_breakdown                                              #
# ------------------------------------------------------------------ #


def test_breakdown_for_demo_user(demo_id):
    categories = queries.get_category_breakdown(demo_id)
    assert len(categories) == 7
    assert categories[0] == {"name": "Shopping", "amount": 2200.0, "pct": 34}
    amounts = [category["amount"] for category in categories]
    assert amounts == sorted(amounts, reverse=True)
    assert all(isinstance(category["pct"], int) for category in categories)
    assert sum(category["pct"] for category in categories) == 100


def test_breakdown_without_expenses(asha_id):
    assert queries.get_category_breakdown(asha_id) == []


@pytest.mark.parametrize(
    "amounts, percentages",
    [
        ([100.0, 100.0, 100.0], [34, 33, 33]),  # Rounding alone gives 99.
        ([396.0, 306.0, 298.0], [39, 31, 30]),  # Rounding alone gives 101.
        ([50.0], [100]),
        ([0.0, 0.0], [0, 0]),
    ],
)
def test_percentages(asha_id, amounts, percentages):
    for name, amount in zip(["Bills", "Food", "Health"], amounts):
        add_expense(asha_id, amount, name)
    categories = queries.get_category_breakdown(asha_id)
    assert [category["pct"] for category in categories] == percentages


# ------------------------------------------------------------------ #
# All queries                                                         #
# ------------------------------------------------------------------ #


def test_queries_exclude_other_users(demo_id, asha_id):
    add_expense(asha_id, 50.0, "Health", description="Asha's vitamins")
    assert queries.get_summary_stats(asha_id) == {
        "total_spent": 50.0,
        "transaction_count": 1,
        "top_category": "Health",
    }
    assert len(queries.get_recent_transactions(asha_id)) == 1
    assert queries.get_category_breakdown(asha_id) == [
        {"name": "Health", "amount": 50.0, "pct": 100}
    ]
    assert queries.get_summary_stats(demo_id)["total_spent"] == 6399.0


# ------------------------------------------------------------------ #
# GET /profile                                                        #
# ------------------------------------------------------------------ #


def test_page_without_expenses(asha_client):
    response = asha_client.get("/profile")
    assert response.status_code == 200
    page = response.text
    assert '<h1 class="profile-name">Asha Rao</h1>' in page
    assert "asha@example.com" in page
    assert "demo@spendly.com" not in page
    assert '<dd class="stat-value">₹0.00</dd>' in page
    assert '<dd class="stat-value">0</dd>' in page
    assert '<dd class="stat-value">—</dd>' in page
    assert "No transactions yet." in page
    assert "No spending to break down yet." in page
    assert "<table" not in page
    assert "category-row" not in page


def test_page_shows_new_expense(asha_client, asha_id):
    assert "Train ticket" not in asha_client.get("/profile").text
    add_expense(asha_id, 1234.5, "Transport", description="Train ticket")
    page = asha_client.get("/profile").text
    assert "Train ticket" in page
    assert '<dd class="stat-value">₹1,234.50</dd>' in page
    assert ">100%</span>" in page


def test_page_shows_member_since(asha_client, asha_id):
    execute(
        "UPDATE users SET created_at = ? WHERE id = ?", ("2026-06-15 10:00:00", asha_id)
    )
    assert "Member since June 2026" in asha_client.get("/profile").text
    execute("UPDATE users SET created_at = NULL WHERE id = ?", (asha_id,))
    assert "Member since" not in asha_client.get("/profile").text


def test_page_shows_dash_for_missing_description(asha_client, asha_id):
    add_expense(asha_id, description=None)
    page = asha_client.get("/profile").text
    assert 'class="cell-description">—</td>' in page
    assert "None" not in page


def test_page_escapes_description(asha_client, asha_id):
    add_expense(asha_id, description="<script>alert(1)</script>")
    page = asha_client.get("/profile").text
    assert "<script>alert(1)</script>" not in page
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page


def test_deleted_user_is_redirected(asha_client, asha_id):
    execute("DELETE FROM users WHERE id = ?", (asha_id,))
    response = asha_client.get("/profile")
    assert response.status_code == 302
    assert response.location == "/login"

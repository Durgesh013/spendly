"""The date filter on GET /profile, and the queries behind it."""

import re
from contextlib import closing
from datetime import date, timedelta
from html import unescape

import pytest

from database import db, queries

ASHA = {"email": "asha@example.com", "password": "s3cret-pass"}
JANUARY = {"date_from": "2026-01-01", "date_to": "2026-01-31"}
EMPTY_RANGE = {"date_from": "2020-01-01", "date_to": "2020-01-31"}
ERROR = "Start date must be before end date."

# (amount, category, date, description)
EXPENSES = [
    (900.0, "Shopping", "2025-12-31", "New Year outfit"),
    (100.0, "Food", "2026-01-01", "Breakfast"),
    (300.0, "Bills", "2026-01-15", "Water bill"),
    (200.0, "Food", "2026-01-31", "Dinner"),
    (800.0, "Health", "2026-02-01", "Dentist"),
]


def add_expenses(user_id, expenses):
    with closing(db.get_db()) as conn, conn:
        conn.executemany(
            "INSERT INTO expenses (user_id, amount, category, date, description) "
            "VALUES (?, ?, ?, ?, ?)",
            [(user_id, *expense) for expense in expenses],
        )


@pytest.fixture
def asha_id(app):
    """A user whose expenses all have fixed dates."""
    user_id = db.create_user("Asha Rao", **ASHA)
    add_expenses(user_id, EXPENSES)
    return user_id


@pytest.fixture
def asha_client(client, asha_id):
    client.post("/login", data=ASHA)
    return client


def get_page(client, **params):
    response = client.get("/profile", query_string=params)
    assert response.status_code == 200
    return response.text


def shown_descriptions(page):
    return re.findall(r'class="cell-description">(.*?)</td>', page)


def shown_stats(page):
    return re.findall(r'class="stat-value">(.*?)</dd>', page)


def shown_categories(page):
    return re.findall(r'class="category-name">(.*?)</span>', page)


def assert_unfiltered(page):
    assert shown_stats(page) == ["₹2,300.00", "5", "Shopping"]
    assert len(shown_descriptions(page)) == 5
    assert len(shown_categories(page)) == 4


def preset_links(page):
    """Return each preset's label mapped to its (href, is_active)."""
    links = re.findall(r'<a href="([^"]*)" class="filter-preset([^>]*)>(.*?)</a>', page)
    return {
        label: (unescape(href), 'is-active" aria-current="true"' in rest)
        for href, rest, label in links
    }


# ------------------------------------------------------------------ #
# Queries                                                             #
# ------------------------------------------------------------------ #


def test_transactions_in_range_include_both_ends(asha_id):
    transactions = queries.get_recent_transactions(asha_id, **JANUARY)
    assert [t["description"] for t in transactions] == [
        "Dinner",
        "Water bill",
        "Breakfast",
    ]


def test_limit_applies_within_range(asha_id):
    transactions = queries.get_recent_transactions(asha_id, limit=2, **JANUARY)
    assert [t["description"] for t in transactions] == ["Dinner", "Water bill"]


def test_stats_in_range(asha_id):
    # Food and Bills tie at 300, so the first by name wins.
    assert queries.get_summary_stats(asha_id, **JANUARY) == {
        "total_spent": 600.0,
        "transaction_count": 3,
        "top_category": "Bills",
    }


def test_breakdown_in_range(asha_id):
    assert queries.get_category_breakdown(asha_id, **JANUARY) == [
        {"name": "Bills", "amount": 300.0, "pct": 50},
        {"name": "Food", "amount": 300.0, "pct": 50},
    ]


def test_breakdown_percentages_in_range_sum_to_100(asha_id):
    add_expenses(asha_id, [(300.0, "Other", "2026-01-10", "Gift")])
    categories = queries.get_category_breakdown(asha_id, **JANUARY)
    assert [category["pct"] for category in categories] == [34, 33, 33]


def test_queries_with_empty_range(asha_id):
    assert queries.get_recent_transactions(asha_id, **EMPTY_RANGE) == []
    assert queries.get_category_breakdown(asha_id, **EMPTY_RANGE) == []
    assert queries.get_summary_stats(asha_id, **EMPTY_RANGE) == {
        "total_spent": 0,
        "transaction_count": 0,
        "top_category": "—",
    }


@pytest.mark.parametrize(
    "bounds",
    [
        {"date_from": "2026-01-01"},
        {"date_to": "2026-01-31"},
    ],
)
@pytest.mark.parametrize(
    "query",
    [
        queries.get_recent_transactions,
        queries.get_summary_stats,
        queries.get_category_breakdown,
    ],
)
def test_one_bound_alone_does_not_filter(asha_id, query, bounds):
    assert query(asha_id, **bounds) == query(asha_id)


def test_filtered_queries_exclude_other_users(asha_id):
    other_id = db.create_user("Ravi Shah", "ravi@example.com", "s3cret-pass")
    add_expenses(other_id, [(50.0, "Other", "2026-01-20", "Ravi's gift")])
    assert queries.get_summary_stats(asha_id, **JANUARY)["total_spent"] == 600.0
    assert len(queries.get_recent_transactions(asha_id, **JANUARY)) == 3
    assert len(queries.get_category_breakdown(asha_id, **JANUARY)) == 2
    assert queries.get_summary_stats(other_id, **JANUARY) == {
        "total_spent": 50.0,
        "transaction_count": 1,
        "top_category": "Other",
    }


# ------------------------------------------------------------------ #
# Preset dates                                                        #
# ------------------------------------------------------------------ #


@pytest.mark.parametrize(
    "day, months, expected",
    [
        (date(2026, 8, 15), 3, date(2026, 5, 15)),
        (date(2026, 5, 31), 3, date(2026, 2, 28)),
        (date(2024, 5, 31), 3, date(2024, 2, 29)),
        (date(2026, 1, 15), 3, date(2025, 10, 15)),
        (date(2026, 3, 31), 6, date(2025, 9, 30)),
        (date(2026, 12, 25), 6, date(2026, 6, 25)),
    ],
)
def test_months_before(app, day, months, expected):
    from app import _months_before

    assert _months_before(day, months) == expected


@pytest.mark.parametrize(
    "today, expected",
    [
        (
            date(2026, 12, 25),
            [
                ("This Month", "2026-12-01", "2026-12-31"),
                ("Last 3 Months", "2026-09-25", "2026-12-25"),
                ("Last 6 Months", "2026-06-25", "2026-12-25"),
                ("All Time", None, None),
            ],
        ),
        (
            date(2024, 2, 29),
            [
                ("This Month", "2024-02-01", "2024-02-29"),
                ("Last 3 Months", "2023-11-29", "2024-02-29"),
                ("Last 6 Months", "2023-08-29", "2024-02-29"),
                ("All Time", None, None),
            ],
        ),
    ],
)
def test_preset_ranges(app, today, expected):
    from app import _date_presets

    presets = _date_presets(today, None, None)
    assert [(p["label"], p["date_from"], p["date_to"]) for p in presets] == expected
    assert [p["label"] for p in presets if p["active"]] == ["All Time"]


# ------------------------------------------------------------------ #
# GET /profile                                                        #
# ------------------------------------------------------------------ #


def test_page_without_parameters_is_unfiltered(asha_client):
    page = get_page(asha_client)
    assert_unfiltered(page)
    assert ERROR not in page


def test_range_filters_every_section(asha_client):
    page = get_page(asha_client, **JANUARY)
    assert shown_stats(page) == ["₹600.00", "3", "Bills"]
    assert shown_descriptions(page) == ["Dinner", "Water bill", "Breakfast"]
    assert shown_categories(page) == ["Bills", "Food"]


def test_single_day_range(asha_client):
    page = get_page(asha_client, date_from="2026-01-15", date_to="2026-01-15")
    assert shown_descriptions(page) == ["Water bill"]
    assert ERROR not in page


def test_unpadded_dates_are_normalised(asha_client):
    page = get_page(asha_client, date_from="2026-1-1", date_to="2026-1-31")
    assert shown_stats(page)[1] == "3"
    assert 'value="2026-01-01"' in page
    assert 'value="2026-01-31"' in page


@pytest.mark.parametrize(
    "params",
    [
        {"date_from": "2026-01-01"},
        {"date_to": "2026-01-31"},
        {"date_from": "", "date_to": ""},
        {"date_from": "not-a-date", "date_to": "2026-01-31"},
        {"date_from": "2026-01-01", "date_to": "2026-02-30"},
        {"date_from": "2026-01-01' OR '1'='1", "date_to": "2026-01-31"},
    ],
)
def test_missing_or_malformed_dates_are_ignored(asha_client, params):
    page = get_page(asha_client, **params)
    assert_unfiltered(page)
    assert 'role="alert"' not in page
    assert preset_links(page)["All Time"] == ("/profile", True)


def test_reversed_range_shows_error_once(asha_client):
    page = get_page(asha_client, date_from="2026-01-31", date_to="2026-01-01")
    assert page.count(ERROR) == 1
    assert_unfiltered(page)
    assert ERROR not in get_page(asha_client)


def test_empty_range(asha_client):
    page = get_page(asha_client, **EMPTY_RANGE)
    assert shown_stats(page) == ["₹0.00", "0", "—"]
    assert "No transactions in this period." in page
    assert "No spending in this period." in page
    assert "No transactions yet." not in page
    assert "No spending to break down yet." not in page


def test_signed_out_visitor_is_redirected(client):
    response = client.get("/profile?date_from=2026-01-31&date_to=2026-01-01")
    assert response.status_code == 302
    assert response.location == "/login"
    with client.session_transaction() as session:
        assert "_flashes" not in session


# ------------------------------------------------------------------ #
# Active state                                                        #
# ------------------------------------------------------------------ #


@pytest.mark.parametrize(
    "label", ["This Month", "Last 3 Months", "Last 6 Months", "All Time"]
)
def test_preset_link_highlights_only_itself(asha_client, label):
    href, _ = preset_links(get_page(asha_client))[label]
    page = asha_client.get(href).text
    active = [name for name, (_, is_active) in preset_links(page).items() if is_active]
    assert active == [label]
    assert 'class="filter-custom"' in page


@pytest.mark.parametrize(
    "label, count",
    [
        ("This Month", 1),
        ("Last 3 Months", 2),
        ("Last 6 Months", 4),
        ("All Time", 5),
    ],
)
def test_preset_link_filters_every_section(client, label, count):
    from app import _months_before

    today = date.today()
    three_months_ago = _months_before(today, 3)
    six_months_ago = _months_before(today, 6)
    # Newest first, with one expense on and one just outside each limit.
    expenses = [
        (500.0, "Food", today, "Today"),
        (400.0, "Bills", three_months_ago, "Three months ago"),
        (
            300.0,
            "Health",
            three_months_ago - timedelta(days=1),
            "Over three months ago",
        ),
        (200.0, "Shopping", six_months_ago, "Six months ago"),
        (100.0, "Other", six_months_ago - timedelta(days=1), "Over six months ago"),
    ]
    ravi = {"email": "ravi@example.com", "password": "s3cret-pass"}
    user_id = db.create_user("Ravi Shah", **ravi)
    add_expenses(user_id, [(a, c, day.isoformat(), d) for a, c, day, d in expenses])
    client.post("/login", data=ravi)

    # Start from a filtered page, so All Time has a filter to remove.
    href, _ = preset_links(get_page(client, **EMPTY_RANGE))[label]
    page = client.get(href).text

    expected = expenses[:count]
    amounts = [f"₹{amount:,.2f}" for amount, *_ in expected]
    total = sum(amount for amount, *_ in expected)
    assert shown_stats(page) == [f"₹{total:,.2f}", str(count), "Food"]
    assert shown_descriptions(page) == [description for *_, description in expected]
    assert shown_categories(page) == [category for _, category, *_ in expected]
    assert re.findall(r'class="cell-amount">(₹.*?)</td>', page) == amounts
    assert re.findall(r'class="category-amount">(.*?)</span>', page) == amounts


def test_custom_range_highlights_only_the_form(asha_client):
    page = get_page(asha_client, **JANUARY)
    assert not any(is_active for _, is_active in preset_links(page).values())
    assert len(preset_links(page)) == 4
    assert 'class="filter-custom is-active"' in page
    assert 'name="date_from" class="form-input" value="2026-01-01"' in page
    assert 'name="date_to" class="form-input" value="2026-01-31"' in page

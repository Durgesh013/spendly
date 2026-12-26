"""Step 6: the date filter on GET /profile.

Based on .claude/specs/06-date-filter-profile-page.md. Where the spec is silent:

* "This Month" runs from the first to the last day of the calendar month.
* "Last 3/6 Months" run from the same day 3/6 months back (clamped to that
  month's length) through today, inclusive.
* An active range with no expenses has its own empty-state messages.

Pages are read through their text, labels and links rather than CSS classes.
"""

import re
from calendar import monthrange
from contextlib import closing
from datetime import date, timedelta
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from database import db

DEMO = {"email": "demo@spendly.com", "password": "demo123"}
ASHA = {"email": "asha@example.com", "password": "s3cret-pass"}

PRESETS = ("This Month", "Last 3 Months", "Last 6 Months", "All Time")
RANGE_ERROR = "Start date must be before end date."
EMPTY_PERIOD_TRANSACTIONS = "No transactions in this period."
EMPTY_PERIOD_SPENDING = "No spending in this period."
EMPTY_TRANSACTIONS = "No transactions yet."
EMPTY_SPENDING = "No spending to break down yet."

# (date, amount, category, description), around the range 10 to 20 January 2026.
LEDGER = [
    ("2026-01-09", 999.0, "Health", "Day before start"),
    ("2026-01-10", 100.0, "Food", "On start date"),
    ("2026-01-15", 250.5, "Transport", "Mid range"),
    ("2026-01-20", 300.0, "Food", "On end date"),
    ("2026-01-21", 5000.0, "Bills", "Day after end"),
]
JANUARY_RANGE = {"date_from": "2026-01-10", "date_to": "2026-01-20"}
IN_RANGE = ["On end date", "Mid range", "On start date"]
EVERYTHING = ["Day after end", *IN_RANGE, "Day before start"]


# ------------------------------------------------------------------ #
# Reading the page                                                    #
# ------------------------------------------------------------------ #

VOID_TAGS = {
    "area",
    "base",
    "br",
    "col",
    "embed",
    "hr",
    "img",
    "input",
    "link",
    "meta",
    "source",
    "track",
    "wbr",
}


class Node:
    def __init__(self, tag, attrs, parent):
        self.tag = tag
        self.attrs = attrs
        self.parent = parent
        self.children = []  # Nodes and strings, in document order.

    def walk(self):
        yield self
        for child in self.children:
            if isinstance(child, Node):
                yield from child.walk()

    def find_all(self, tag):
        return [node for node in self.walk() if node.tag == tag]

    @property
    def text(self):
        parts = (c.text if isinstance(c, Node) else c for c in self.children)
        return " ".join(" ".join(parts).split())


class TreeBuilder(HTMLParser):
    """A minimal DOM. HTMLParser unescapes attributes, so &amp; in hrefs is handled."""

    def __init__(self):
        super().__init__()
        self.root = Node("document", {}, None)
        self.current = self.root

    def handle_starttag(self, tag, attrs):
        node = Node(tag, dict(attrs), self.current)
        self.current.children.append(node)
        if tag not in VOID_TAGS:
            self.current = node

    def handle_startendtag(self, tag, attrs):
        self.current.children.append(Node(tag, dict(attrs), self.current))

    def handle_endtag(self, tag):
        node = self.current
        while node.parent is not None:
            if node.tag == tag:
                self.current = node.parent
                return
            node = node.parent

    def handle_data(self, data):
        self.current.children.append(data)


def parse(html):
    builder = TreeBuilder()
    builder.feed(html)
    builder.close()
    return builder.root


class ProfilePage:
    def __init__(self, response):
        assert response.status_code == 200, "Expected the profile page"
        self.html = response.text
        self.tree = parse(self.html)

    def stat(self, label):
        for term in self.tree.find_all("dt"):
            if term.text == label:
                values = term.parent.find_all("dd")
                assert len(values) == 1, f"Expected one value for {label!r}"
                return values[0].text
        pytest.fail(f"No summary stat labelled {label!r}")

    @property
    def stats(self):
        """(total spent, number of transactions, top category)."""
        return tuple(
            self.stat(label)
            for label in ("Total spent", "Transactions", "Top category")
        )

    def section(self, title):
        for heading in self.tree.find_all("h2"):
            if heading.text == title:
                return heading.parent
        pytest.fail(f"No section titled {title!r}")

    @property
    def rows(self):
        """Transaction rows as lists of cell text: date, description, category, amount."""
        rows = self.section("Recent Transactions").find_all("tr")
        cells = [[cell.text for cell in row.find_all("td")] for row in rows]
        return [row for row in cells if row]

    @property
    def descriptions(self):
        return [row[1] for row in self.rows]

    @property
    def categories(self):
        """The breakdown as (name, amount, percentage), in display order."""
        result = []
        for item in self.section("By Category").find_all("li"):
            match = re.fullmatch(r"(.+?) (₹[\d,]+\.\d{2}) (\d+) ?%", item.text)
            assert match, f"Unexpected category row: {item.text!r}"
            result.append((match[1], match[2], int(match[3])))
        return result

    def preset_link(self, label):
        links = [a for a in self.tree.find_all("a") if a.text == label]
        assert len(links) == 1, f"Expected exactly one {label!r} link"
        return links[0]

    def preset_href(self, label):
        return self.preset_link(label).attrs["href"]

    def highlighted_presets(self):
        """Labels of the preset links whose markup differs from the others."""
        looks = {
            label: tuple(
                (
                    node.tag,
                    tuple(
                        sorted(
                            (name, value or "")
                            for name, value in node.attrs.items()
                            if name != "href"
                        )
                    ),
                )
                for node in self.preset_link(label).walk()
            )
            for label in PRESETS
        }
        values = list(looks.values())
        return [label for label, look in looks.items() if values.count(look) == 1]

    @property
    def custom_form(self):
        forms = [
            form
            for form in self.tree.find_all("form")
            if any(i.attrs.get("name") == "date_from" for i in form.find_all("input"))
        ]
        assert len(forms) == 1, "Expected one custom date range form"
        return forms[0]

    def date_input(self, name):
        inputs = [
            i for i in self.custom_form.find_all("input") if i.attrs.get("name") == name
        ]
        assert len(inputs) == 1, f"Expected one {name!r} input"
        return inputs[0]

    def custom_range_look(self):
        """Markup of the custom range form and its wrappers, ignoring field values."""
        nodes = list(self.custom_form.walk())
        parent = self.custom_form.parent
        while parent is not None:
            nodes.append(parent)
            parent = parent.parent
        return [
            (
                node.tag,
                sorted(
                    (name, value or "")
                    for name, value in node.attrs.items()
                    if name != "value"
                ),
            )
            for node in nodes
        ]


def view(client, **params):
    return ProfilePage(client.get("/profile", query_string=params))


# ------------------------------------------------------------------ #
# Data helpers and fixtures                                           #
# ------------------------------------------------------------------ #


def add_expense(user_id, day, amount=100.0, category="Food", description="Lunch"):
    with closing(db.get_db()) as conn, conn:
        conn.execute(
            "INSERT INTO expenses (user_id, amount, category, date, description) "
            "VALUES (?, ?, ?, ?, ?)",
            (user_id, amount, category, str(day), description),
        )


def snapshot():
    with closing(db.get_db()) as conn:
        return {
            "users": [
                tuple(r) for r in conn.execute("SELECT * FROM users ORDER BY id")
            ],
            "expenses": [
                tuple(r) for r in conn.execute("SELECT * FROM expenses ORDER BY id")
            ],
        }


def months_back(day, months):
    total = day.year * 12 + (day.month - 1) - months
    year, month = total // 12, total % 12 + 1
    return date(year, month, min(day.day, monthrange(year, month)[1]))


def preset_range(label, today):
    """The (first, last) day each dated preset should cover."""
    if label == "This Month":
        return today.replace(day=1), today.replace(
            day=monthrange(today.year, today.month)[1]
        )
    months = {"Last 3 Months": 3, "Last 6 Months": 6}[label]
    return months_back(today, months), today


def query_of(href):
    return {key: values[0] for key, values in parse_qs(urlsplit(href).query).items()}


def sign_in(client, credentials):
    response = client.post("/login", data=credentials)
    assert response.status_code == 302, "Sign in should succeed"
    return client


@pytest.fixture
def asha_id(app):
    return db.create_user("Asha Rao", **ASHA)


@pytest.fixture
def asha_client(client, asha_id):
    return sign_in(client, ASHA)


@pytest.fixture
def ledger_client(asha_client, asha_id):
    for day, amount, category, description in LEDGER:
        add_expense(asha_id, day, amount, category, description)
    return asha_client


@pytest.fixture
def demo_client(client):
    return sign_in(client, DEMO)


# ------------------------------------------------------------------ #
# Auth guard                                                          #
# ------------------------------------------------------------------ #


@pytest.mark.parametrize(
    "params",
    [
        {},
        JANUARY_RANGE,
        {"date_from": "not-a-date", "date_to": "2026-01-20"},
        {"date_from": "2026-01-20", "date_to": "2026-01-10"},
    ],
    ids=["no-filter", "valid", "malformed", "reversed"],
)
def test_signed_out_request_redirects_to_login(client, params):
    response = client.get("/profile", query_string=params)
    assert response.status_code == 302, "Signed-out users must be redirected"
    assert urlsplit(response.location).path == "/login"
    assert "₹" not in response.text, "No spending data may leak"


def test_filtered_request_after_logout_redirects_to_login(demo_client):
    demo_client.get("/logout")
    response = demo_client.get("/profile", query_string=JANUARY_RANGE)
    assert response.status_code == 302
    assert urlsplit(response.location).path == "/login"


# ------------------------------------------------------------------ #
# Unfiltered view and filter bar                                      #
# ------------------------------------------------------------------ #


def test_no_query_params_shows_all_expenses(demo_client):
    page = view(demo_client)
    assert page.stats == ("₹6,399.00", "8", "Shopping")
    assert len(page.rows) == 8
    assert len(page.categories) == 7
    assert page.categories[0][:2] == ("Shopping", "₹2,200.00")
    assert sum(pct for _, _, pct in page.categories) == 100
    assert RANGE_ERROR not in page.html


def test_filter_bar_is_above_summary_stats(demo_client):
    page = view(demo_client)
    stats_at = page.html.index("Total spent")
    for label in PRESETS:
        assert page.html.index(label) < stats_at, f"{label} should precede the stats"
    assert page.html.index('name="date_from"') < stats_at
    assert page.html.index('name="date_to"') < stats_at


def test_custom_range_form_submits_dates_to_profile_by_get(demo_client):
    page = view(demo_client)
    form = page.custom_form
    assert form.attrs.get("method", "get").lower() == "get"
    assert urlsplit(form.attrs.get("action") or "/profile").path == "/profile"
    assert page.date_input("date_from").attrs.get("type") == "date"
    assert page.date_input("date_to").attrs.get("type") == "date"
    submits = [
        b.text
        for b in form.find_all("button")
        if b.attrs.get("type", "submit") == "submit"
    ] + [
        i.attrs.get("value")
        for i in form.find_all("input")
        if i.attrs.get("type") == "submit"
    ]
    assert "Apply" in submits, "Expected an Apply submit button"


def test_all_time_link_has_no_query_params(demo_client):
    href = urlsplit(view(demo_client, **JANUARY_RANGE).preset_href("All Time"))
    assert href.path == "/profile"
    assert href.query == "", "All Time must be a clean /profile URL"


def test_all_time_link_removes_active_filter(ledger_client):
    filtered = view(ledger_client, **JANUARY_RANGE)
    assert filtered.descriptions == IN_RANGE

    page = ProfilePage(ledger_client.get(filtered.preset_href("All Time")))
    assert page.descriptions == EVERYTHING
    assert page.stats == ("₹6,649.50", "5", "Bills")
    assert len(page.categories) == 4


# ------------------------------------------------------------------ #
# Presets                                                             #
# ------------------------------------------------------------------ #


@pytest.mark.parametrize("label", ["This Month", "Last 3 Months", "Last 6 Months"])
def test_preset_link_carries_expected_range(demo_client, label):
    first, last = preset_range(label, date.today())
    href = view(demo_client).preset_href(label)
    assert urlsplit(href).path == "/profile"
    assert query_of(href) == {
        "date_from": first.isoformat(),
        "date_to": last.isoformat(),
    }


@pytest.mark.parametrize("label", ["This Month", "Last 3 Months", "Last 6 Months"])
def test_preset_filters_all_sections_to_its_window(asha_client, asha_id, label):
    first, last = preset_range(label, date.today())
    one_day = timedelta(days=1)
    add_expense(asha_id, first - one_day, 5000.0, "Bills", "Just before")
    add_expense(asha_id, first, 100.0, "Food", "First day")
    add_expense(asha_id, last, 200.0, "Transport", "Last day")
    add_expense(asha_id, last + one_day, 7000.0, "Health", "Just after")

    href = view(asha_client).preset_href(label)
    page = ProfilePage(asha_client.get(href))

    assert page.descriptions == ["Last day", "First day"]
    assert page.stats == ("₹300.00", "2", "Transport")
    assert page.categories == [("Transport", "₹200.00", 67), ("Food", "₹100.00", 33)]


def test_this_month_includes_all_current_month_seed_data(demo_client, app):
    demo_id = db.authenticate_user(**DEMO)
    previous = date.today().replace(day=1) - timedelta(days=1)
    add_expense(demo_id, previous, 1000.0, "Bills", "Last month's bill")

    page = ProfilePage(demo_client.get(view(demo_client).preset_href("This Month")))

    assert page.stats == ("₹6,399.00", "8", "Shopping")
    assert "Last month's bill" not in page.descriptions


@pytest.mark.parametrize(
    "today, label, first, last",
    [
        (date(2026, 5, 31), "Last 3 Months", "2026-02-28", "2026-05-31"),
        (date(2024, 5, 31), "Last 3 Months", "2024-02-29", "2024-05-31"),
        (date(2026, 12, 31), "Last 6 Months", "2026-06-30", "2026-12-31"),
        (date(2026, 1, 15), "Last 3 Months", "2025-10-15", "2026-01-15"),
        (date(2026, 3, 10), "Last 6 Months", "2025-09-10", "2026-03-10"),
        (date(2028, 2, 10), "This Month", "2028-02-01", "2028-02-29"),
        (date(2026, 12, 5), "This Month", "2026-12-01", "2026-12-31"),
    ],
    ids=[
        "clamp",
        "clamp-leap",
        "clamp-30-days",
        "year-3",
        "year-6",
        "leap-february",
        "december",
    ],
)
def test_preset_dates_at_calendar_edges(
    demo_client, monkeypatch, today, label, first, last
):
    class FrozenDate(date):
        @classmethod
        def today(cls):
            return cls(today.year, today.month, today.day)

    # Assumes app.py gets the current day from its imported `date`.
    monkeypatch.setattr("app.date", FrozenDate)

    href = view(demo_client).preset_href(label)
    assert query_of(href) == {"date_from": first, "date_to": last}


def test_unfiltered_view_highlights_all_time(demo_client):
    assert view(demo_client).highlighted_presets() == ["All Time"]


@pytest.mark.parametrize("label", PRESETS)
def test_following_preset_highlights_only_that_preset(demo_client, label):
    href = view(demo_client).preset_href(label)
    page = ProfilePage(demo_client.get(href))
    assert page.highlighted_presets() == [label]


# ------------------------------------------------------------------ #
# Custom range                                                        #
# ------------------------------------------------------------------ #


def test_custom_range_filters_transactions_inclusively(ledger_client):
    page = view(ledger_client, **JANUARY_RANGE)
    assert page.descriptions == IN_RANGE


def test_custom_range_filters_summary_stats(ledger_client):
    page = view(ledger_client, **JANUARY_RANGE)
    assert page.stats == ("₹650.50", "3", "Food")


def test_custom_range_recalculates_category_breakdown(ledger_client):
    page = view(ledger_client, **JANUARY_RANGE)
    assert page.categories == [("Food", "₹400.00", 61), ("Transport", "₹250.50", 39)]


def test_filtered_percentages_still_sum_to_100(asha_client, asha_id):
    for category in ("Bills", "Food", "Health"):
        add_expense(asha_id, "2026-01-15", 100.0, category)
    add_expense(asha_id, "2026-02-15", 900.0, "Shopping")

    page = view(asha_client, **JANUARY_RANGE)

    assert [pct for _, _, pct in page.categories] == [34, 33, 33]


def test_single_day_range_is_valid(ledger_client):
    page = view(ledger_client, date_from="2026-01-15", date_to="2026-01-15")
    assert page.descriptions == ["Mid range"]
    assert page.stats == ("₹250.50", "1", "Transport")
    assert RANGE_ERROR not in page.html


def test_unpadded_dates_accepted_by_strptime_filter_correctly(ledger_client):
    page = view(ledger_client, date_from="2026-1-10", date_to="2026-1-20")
    assert page.descriptions == IN_RANGE


def test_filtered_list_keeps_newest_first_and_limit_of_ten(asha_client, asha_id):
    # Inserted out of order, so that date order differs from insertion order.
    for day in (5, 12, 1, 9, 3, 11, 2, 8, 6, 10, 4, 7):
        add_expense(asha_id, f"2026-01-{day:02}", description=f"January {day}")
    for day in range(1, 4):
        add_expense(asha_id, f"2026-02-{day:02}", description=f"February {day}")

    page = view(asha_client, date_from="2026-01-01", date_to="2026-01-31")

    assert page.descriptions == [f"January {day}" for day in range(12, 2, -1)]
    assert page.stats == ("₹1,200.00", "12", "Food"), "Totals are not limited"
    assert page.categories == [("Food", "₹1,200.00", 100)]


def test_filtered_view_excludes_other_users(ledger_client):
    # The demo user's seed data falls in the current month.
    first, last = preset_range("This Month", date.today())
    other_id = db.create_user("Ravi", "ravi@example.com", "another-pass")
    add_expense(other_id, "2026-01-15", 8888.0, "Shopping", "Ravi's shoes")

    january = view(ledger_client, **JANUARY_RANGE)
    assert january.descriptions == IN_RANGE
    assert january.stats == ("₹650.50", "3", "Food")

    this_month = view(ledger_client, date_from=first, date_to=last)
    assert "Dinner out" not in this_month.descriptions
    assert "New shoes" not in this_month.descriptions


def test_custom_range_prefills_date_fields(ledger_client):
    page = view(ledger_client, **JANUARY_RANGE)
    assert page.date_input("date_from").attrs.get("value") == "2026-01-10"
    assert page.date_input("date_to").attrs.get("value") == "2026-01-20"


def test_custom_range_is_indicated_instead_of_a_preset(ledger_client):
    unfiltered = view(ledger_client)
    custom = view(ledger_client, **JANUARY_RANGE)
    assert custom.highlighted_presets() == [], "No preset matches a custom range"
    assert (
        custom.custom_range_look() != unfiltered.custom_range_look()
    ), "The custom range fields should be marked as active"


@pytest.mark.parametrize("params", [{}, JANUARY_RANGE], ids=["all-time", "custom"])
def test_every_amount_shows_rupee_symbol(ledger_client, params):
    page = view(ledger_client, **params)
    assert page.stats[0].startswith("₹")
    assert page.rows and all(row[3].startswith("₹") for row in page.rows)
    assert page.categories and all(c[1].startswith("₹") for c in page.categories)
    assert "$" not in page.html


# ------------------------------------------------------------------ #
# Empty states                                                        #
# ------------------------------------------------------------------ #


def assert_empty_period(page):
    assert page.stats == ("₹0.00", "0", "—")
    assert page.rows == []
    assert page.categories == []
    assert EMPTY_PERIOD_TRANSACTIONS in page.html
    assert EMPTY_PERIOD_SPENDING in page.html
    assert EMPTY_TRANSACTIONS not in page.html
    assert EMPTY_SPENDING not in page.html


def test_range_without_expenses_shows_period_empty_state(ledger_client):
    page = view(ledger_client, date_from="2020-01-01", date_to="2020-12-31")
    assert_empty_period(page)
    assert RANGE_ERROR not in page.html


def test_filtered_user_without_any_expenses_shows_period_empty_state(asha_client):
    assert_empty_period(view(asha_client, **JANUARY_RANGE))


def test_unfiltered_user_without_expenses_keeps_original_messages(asha_client):
    page = view(asha_client)
    assert page.stats == ("₹0.00", "0", "—")
    assert EMPTY_TRANSACTIONS in page.html
    assert EMPTY_SPENDING in page.html
    assert EMPTY_PERIOD_TRANSACTIONS not in page.html
    assert EMPTY_PERIOD_SPENDING not in page.html


# ------------------------------------------------------------------ #
# Invalid input                                                       #
# ------------------------------------------------------------------ #


def assert_unfiltered_ledger(page):
    assert page.descriptions == EVERYTHING
    assert page.stats == ("₹6,649.50", "5", "Bills")
    assert len(page.categories) == 4
    assert page.highlighted_presets() == ["All Time"]


@pytest.mark.parametrize(
    "params",
    [
        {"date_from": "2026-01-10"},
        {"date_to": "2026-01-20"},
        {"date_from": "", "date_to": ""},
        {"date_from": "2026-01-10", "date_to": ""},
        {"date_from": "", "date_to": "2026-01-20"},
    ],
    ids=["only-from", "only-to", "both-empty", "empty-to", "empty-from"],
)
def test_absent_date_falls_back_to_all_time(ledger_client, params):
    page = view(ledger_client, **params)
    assert_unfiltered_ledger(page)
    assert RANGE_ERROR not in page.html


@pytest.mark.parametrize(
    "bad_value",
    [
        "not-a-date",
        "2026-13-01",
        "2026-02-30",
        "2026-02-29",
        "15/01/2026",
        "20260115",
        "2026-01",
        "2026-01-15T00:00:00",
        "   ",
        "9" * 5000,
        "2026-01-15' OR '1'='1",
        "2026-01-15'; DROP TABLE expenses; --",
    ],
    ids=[
        "words",
        "month-13",
        "february-30",
        "non-leap",
        "slashes",
        "compact",
        "no-day",
        "timestamp",
        "spaces",
        "very-long",
        "sql-or",
        "sql-drop",
    ],
)
@pytest.mark.parametrize("field", ["date_from", "date_to"])
def test_malformed_date_silently_falls_back_to_all_time(
    ledger_client, field, bad_value
):
    page = view(ledger_client, **{**JANUARY_RANGE, field: bad_value})
    assert_unfiltered_ledger(page)
    assert RANGE_ERROR not in page.html, "Malformed input must not flash an error"


@pytest.mark.parametrize(
    "date_from, date_to",
    [
        ("2026-01-20", "2026-01-10"),
        ("2026-01-16", "2026-01-15"),
        ("2027-01-01", "2026-01-01"),
    ],
    ids=["ten-days", "one-day", "one-year"],
)
def test_reversed_range_flashes_error_and_shows_all_time(
    ledger_client, date_from, date_to
):
    page = view(ledger_client, date_from=date_from, date_to=date_to)
    assert RANGE_ERROR in page.html
    assert_unfiltered_ledger(page)


def test_reversed_range_error_does_not_persist(ledger_client):
    first = view(ledger_client, date_from="2026-01-20", date_to="2026-01-10")
    assert first.html.count(RANGE_ERROR) == 1
    assert RANGE_ERROR not in view(ledger_client).html


# ------------------------------------------------------------------ #
# Side effects and styling rules                                      #
# ------------------------------------------------------------------ #


def test_viewing_with_filters_does_not_change_data(ledger_client):
    before = snapshot()

    for params in (
        {},
        JANUARY_RANGE,
        {"date_from": "2020-01-01", "date_to": "2020-01-31"},
        {"date_from": "2026-01-20", "date_to": "2026-01-10"},
        {"date_from": "not-a-date", "date_to": "2026-01-20"},
        {"date_from": "2026-01-01'; DELETE FROM expenses; --", "date_to": "2026-01-20"},
    ):
        view(ledger_client, **params)
    page = view(ledger_client)
    for label in PRESETS:
        ProfilePage(ledger_client.get(page.preset_href(label)))

    assert snapshot() == before, "Filtering must be read-only"


def test_filtered_page_has_no_inline_styles(ledger_client):
    page = view(ledger_client, **JANUARY_RANGE)
    assert not page.tree.find_all("style"), "No inline <style> tags"
    assert not [n.tag for n in page.tree.walk() if "style" in n.attrs]


def test_profile_stylesheet_uses_no_hex_colours(app):
    css = (Path(app.static_folder) / "css" / "profile.css").read_text(encoding="utf-8")
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.DOTALL)
    hex_colours = re.findall(r":[^;{}]*?(#[0-9a-fA-F]{3,8})\b", css)
    assert hex_colours == [], "Colours must come from CSS variables"

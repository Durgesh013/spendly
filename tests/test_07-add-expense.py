"""Tests for Step 7, Add Expense, written from .claude/specs/07-add-expense.md.

The `app` fixture (conftest.py) gives each test a fresh seeded temporary
database, and `client` comes from pytest-flask.
"""

from contextlib import closing
from datetime import date, timedelta
from html.parser import HTMLParser

import pytest
from flask import url_for

from database import db

SPEC_CATEGORIES = (
    "Food",
    "Transport",
    "Bills",
    "Health",
    "Entertainment",
    "Shopping",
    "Other",
)

AMOUNT_ERROR = (
    "Please enter an amount between ₹0.01 and ₹99,999,999.99, "
    "with up to 2 decimal places."
)
CATEGORY_ERROR = "Please choose a category."
DATE_ERROR = "Please enter a valid date."
DESCRIPTION_ERROR = "Description must be 200 characters or fewer."
SUCCESS_MESSAGE = "Expense added."
RANGE_ERROR = "Start date must be before end date."

FIELDS = ("amount", "category", "date", "description")
PASSWORD = "password123"


# ------------------------------------------------------------------ #
# HTML helpers                                                        #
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
    def __init__(self, tag, attrs=None, parent=None):
        self.tag = tag
        self.attrs = dict(attrs or {})
        self.parent = parent
        self.children = []  # Nodes and strings, in document order

    def walk(self):
        yield self
        for child in self.children:
            if isinstance(child, Node):
                yield from child.walk()

    def find_all(self, tag=None, **attrs):
        return [
            node
            for node in self.walk()
            if (tag is None or node.tag == tag)
            and all(node.attrs.get(key) == value for key, value in attrs.items())
        ]

    def find(self, tag=None, **attrs):
        matches = self.find_all(tag, **attrs)
        assert matches, f"Expected a <{tag or '*'}> element matching {attrs}"
        return matches[0]

    @property
    def classes(self):
        return (self.attrs.get("class") or "").split()

    def raw_text(self):
        return "".join(
            child if isinstance(child, str) else child.raw_text()
            for child in self.children
        )

    @property
    def text(self):
        """Text content with runs of whitespace collapsed."""
        return " ".join(self.raw_text().split())


class TreeBuilder(HTMLParser):
    def __init__(self):
        super().__init__()
        self.root = Node("document")
        self.current = self.root

    def handle_starttag(self, tag, attrs):
        node = Node(tag, attrs, self.current)
        self.current.children.append(node)
        if tag not in VOID_TAGS:
            self.current = node

    def handle_startendtag(self, tag, attrs):
        self.current.children.append(Node(tag, attrs, self.current))

    def handle_endtag(self, tag):
        node = self.current
        while node is not self.root and node.tag != tag:
            node = node.parent
        if node is not self.root:
            self.current = node.parent

    def handle_data(self, data):
        self.current.children.append(data)


def parse(response):
    builder = TreeBuilder()
    builder.feed(response.get_data(as_text=True))
    builder.close()
    return builder.root


def form_values(page):
    """Return what the add-expense form currently holds."""
    selected = [
        option.attrs.get("value")
        for option in page.find("select", name="category").find_all("option")
        if "selected" in option.attrs
    ]
    return {
        "amount": page.find("input", name="amount").attrs.get("value") or "",
        "category": selected[0] if selected else "",
        "date": page.find("input", name="date").attrs.get("value") or "",
        "description": (
            page.find("input", name="description").attrs.get("value") or ""
            if page.find_all("input", name="description")
            else page.find("textarea", name="description").raw_text().strip()
        ),
    }


def card(page, title):
    """Return the profile card whose heading is `title`."""
    for section in page.find_all("section"):
        if any(heading.text == title for heading in section.find_all("h2")):
            return section
    raise AssertionError(f"No card titled {title!r}")


def filter_card(page):
    for section in page.find_all("section"):
        if section.find_all("input", name="date_from"):
            return section
    raise AssertionError("No date filter card")


def transaction_rows(page):
    """Return Recent Transactions as [date, description, category, amount, action]."""
    rows = card(page, "Recent Transactions").find_all("tr")
    return [
        [cell.text for cell in row.find_all("td")] for row in rows if row.find_all("td")
    ]


def stat(page, label):
    for term in page.find_all("dt"):
        if term.text == label:
            return term.parent.find("dd").text
    raise AssertionError(f"No stat labelled {label!r}")


def category_rows(page):
    return [item.text for item in card(page, "By Category").find_all("li")]


def success_elements(page):
    """Return the innermost elements that show the success message."""
    return [
        node
        for node in page.walk()
        if node.text == SUCCESS_MESSAGE
        and not any(
            isinstance(child, Node) and child.text == SUCCESS_MESSAGE
            for child in node.children
        )
    ]


# ------------------------------------------------------------------ #
# App and database helpers                                            #
# ------------------------------------------------------------------ #


def path_for(app, endpoint, **values):
    with app.test_request_context():
        return url_for(endpoint, **values)


def make_user(email, name="Test User"):
    return db.create_user(name, email, PASSWORD)


def sign_in(client, app, email):
    response = client.post(
        path_for(app, "login"), data={"email": email, "password": PASSWORD}
    )
    assert response.status_code == 302, "Sign-in during test setup failed"


def all_expenses():
    with closing(db.get_db()) as conn:
        return [dict(row) for row in conn.execute("SELECT * FROM expenses ORDER BY id")]


def expenses_of(user_id):
    return [row for row in all_expenses() if row["user_id"] == user_id]


def delete_user(user_id):
    with closing(db.get_db()) as conn, conn:
        conn.execute("DELETE FROM expenses WHERE user_id = ?", (user_id,))
        conn.execute("DELETE FROM users WHERE id = ?", (user_id,))


def valid_form(**overrides):
    form = {
        "amount": "250.50",
        "category": "Food",
        "date": date.today().isoformat(),
        "description": "Lunch with team",
    }
    form.update(overrides)
    return form


@pytest.fixture
def user_id(app):
    """A new account with no expenses."""
    return make_user("new@example.com", "New User")


@pytest.fixture
def auth_client(client, app, user_id):
    sign_in(client, app, "new@example.com")
    return client


@pytest.fixture
def add_url(app):
    return path_for(app, "add_expense")


@pytest.fixture
def profile_url(app):
    return path_for(app, "profile")


def assert_rejected(client, add_url, data, message):
    """Post data and check the spec's response to an invalid submission."""
    before = all_expenses()

    response = client.post(add_url, data=data)

    assert response.status_code == 400, f"Expected 400 for {data!r}"
    page = parse(response)
    alerts = [node.text for node in page.find_all(role="alert")]
    assert alerts == [message], f"Expected only {message!r}, got {alerts!r}"
    assert all_expenses() == before, "An invalid submission must save nothing"
    return page


def assert_saved(client, add_url, profile_url, user_id, data):
    """Post data, check it was accepted, and return the single new row."""
    before = expenses_of(user_id)

    response = client.post(add_url, data=data)

    assert response.status_code == 302, f"Expected a redirect for {data!r}"
    assert response.headers["Location"] == profile_url
    added = [row for row in expenses_of(user_id) if row not in before]
    assert len(added) == 1, "Exactly one expense should be saved"
    return added[0]


# ------------------------------------------------------------------ #
# Database layer                                                      #
# ------------------------------------------------------------------ #


class TestDatabaseHelpers:
    def test_categories_constant_holds_the_seven_spec_categories(self):
        assert isinstance(db.CATEGORIES, tuple), "CATEGORIES should be a tuple"
        assert db.CATEGORIES == SPEC_CATEGORIES

    def test_create_expense_inserts_row_and_returns_new_id(self, user_id):
        new_id = db.create_expense(user_id, 12.5, "Bills", "2026-03-04", None)

        [row] = expenses_of(user_id)
        assert row["id"] == new_id, "Should return the id of the inserted row"
        assert row["amount"] == 12.5
        assert row["category"] == "Bills"
        assert row["date"] == "2026-03-04"
        assert row["description"] is None
        assert row["created_at"], "created_at should be filled in"


# ------------------------------------------------------------------ #
# Auth guard                                                          #
# ------------------------------------------------------------------ #


class TestAuthGuard:
    def test_get_signed_out_redirects_to_login(self, client, app, add_url):
        response = client.get(add_url)

        assert response.status_code == 302
        assert response.headers["Location"] == path_for(app, "login")

    @pytest.mark.parametrize(
        "data",
        [valid_form(), valid_form(amount="abc"), {}],
        ids=["valid", "invalid", "empty"],
    )
    def test_post_signed_out_redirects_to_login_and_saves_nothing(
        self, client, app, add_url, data
    ):
        before = all_expenses()

        response = client.post(add_url, data=data)

        assert response.status_code == 302, "Session is checked before the form"
        assert response.headers["Location"] == path_for(app, "login")
        assert all_expenses() == before

    def test_get_with_deleted_account_redirects_to_login(
        self, auth_client, app, add_url, user_id
    ):
        delete_user(user_id)

        response = auth_client.get(add_url)

        assert response.status_code == 302
        assert response.headers["Location"] == path_for(app, "login")

    @pytest.mark.parametrize(
        "data",
        [valid_form(), valid_form(amount="abc")],
        ids=["valid", "invalid"],
    )
    def test_post_with_deleted_account_redirects_to_login_and_saves_nothing(
        self, auth_client, app, add_url, user_id, data
    ):
        delete_user(user_id)
        before = all_expenses()

        response = auth_client.post(add_url, data=data)

        assert response.status_code == 302
        assert response.headers["Location"] == path_for(app, "login")
        assert all_expenses() == before

    def test_post_after_logout_redirects_to_login_and_saves_nothing(
        self, auth_client, app, add_url
    ):
        auth_client.get(path_for(app, "logout"))
        before = all_expenses()

        response = auth_client.post(add_url, data=valid_form())

        assert response.status_code == 302
        assert response.headers["Location"] == path_for(app, "login")
        assert all_expenses() == before


# ------------------------------------------------------------------ #
# The form                                                            #
# ------------------------------------------------------------------ #


class TestAddExpenseForm:
    def test_get_signed_in_shows_empty_form_with_todays_date(
        self, auth_client, add_url
    ):
        first_day = date.today().isoformat()
        response = auth_client.get(add_url)
        last_day = date.today().isoformat()

        assert response.status_code == 200
        page = parse(response)
        values = form_values(page)
        assert values["date"] in {first_day, last_day}, "Date should default to today"
        assert values["amount"] == ""
        assert values["category"] == ""
        assert values["description"] == ""
        assert not page.find_all(role="alert"), "A fresh form has no error"

    def test_get_offers_exactly_the_seven_categories(self, auth_client, add_url):
        page = parse(auth_client.get(add_url))

        options = page.find("select", name="category").find_all("option")
        values = [o.attrs.get("value", o.text) for o in options]
        assert [value for value in values if value] == list(SPEC_CATEGORIES)

    def test_form_posts_to_add_expense_with_submit_button_and_cancel_link(
        self, auth_client, add_url, profile_url
    ):
        page = parse(auth_client.get(add_url))

        [form] = [f for f in page.find_all("form") if f.find_all(name="amount")]
        assert form.attrs.get("method", "").lower() == "post"
        assert form.attrs.get("action", add_url) in ("", add_url)
        assert any(b.text == "Add expense" for b in form.find_all("button"))
        cancel = [a for a in page.find_all("a") if a.text == "Cancel"]
        assert [a.attrs.get("href") for a in cancel] == [profile_url]

    @pytest.mark.parametrize("field", FIELDS)
    def test_every_field_has_a_label(self, auth_client, add_url, field):
        page = parse(auth_client.get(add_url))

        [control] = [
            n
            for n in page.find_all(name=field)
            if n.tag in ("input", "select", "textarea")
        ]
        labels = page.find_all("label", **{"for": control.attrs.get("id")})
        assert control.attrs.get("id") and len(labels) == 1, f"{field} needs a label"
        assert labels[0].text

    def test_form_page_shows_rupees_and_has_no_inline_styles(
        self, auth_client, add_url
    ):
        response = auth_client.get(add_url)
        page = parse(response)
        body = response.get_data(as_text=True)

        assert "₹" in body, "Currency should be shown as rupees"
        assert "£" not in body and "$" not in body
        assert not page.find_all("style"), "No <style> blocks"
        assert not [n for n in page.walk() if "style" in n.attrs], "No inline styles"


# ------------------------------------------------------------------ #
# Successful submission                                               #
# ------------------------------------------------------------------ #


class TestValidSubmission:
    def test_post_valid_details_saves_expense_and_redirects_to_profile(
        self, auth_client, add_url, profile_url, user_id
    ):
        row = assert_saved(
            auth_client,
            add_url,
            profile_url,
            user_id,
            valid_form(
                amount="1234.56",
                category="Health",
                date="2026-03-04",
                description="Pharmacy",
            ),
        )

        assert row["user_id"] == user_id
        assert row["amount"] == pytest.approx(1234.56)
        assert row["category"] == "Health"
        assert row["date"] == "2026-03-04"
        assert row["description"] == "Pharmacy"

    @pytest.mark.parametrize(
        "amount, stored",
        [
            ("0.01", 0.01),
            ("1", 1.0),
            ("12.5", 12.5),
            ("10.55", 10.55),
            ("100.00", 100.0),
            ("99999999", 99999999.0),
            ("99999999.99", 99999999.99),
        ],
    )
    def test_post_amount_within_limits_is_saved(
        self, auth_client, add_url, profile_url, user_id, amount, stored
    ):
        row = assert_saved(
            auth_client, add_url, profile_url, user_id, valid_form(amount=amount)
        )

        assert row["amount"] == pytest.approx(stored, abs=0.001)

    @pytest.mark.parametrize("category", SPEC_CATEGORIES)
    def test_post_each_category_is_saved(
        self, auth_client, add_url, profile_url, user_id, category
    ):
        row = assert_saved(
            auth_client,
            add_url,
            profile_url,
            user_id,
            valid_form(category=category),
        )

        assert row["category"] == category

    @pytest.mark.parametrize(
        "expense_date",
        [
            (date.today() + timedelta(days=45)).isoformat(),
            "2099-12-31",
            "2020-01-01",
            "2028-02-29",
        ],
        ids=["upcoming", "far_future", "past", "leap_day"],
    )
    def test_post_future_past_and_leap_dates_are_saved(
        self, auth_client, add_url, profile_url, user_id, expense_date
    ):
        row = assert_saved(
            auth_client,
            add_url,
            profile_url,
            user_id,
            valid_form(date=expense_date),
        )

        assert row["date"] == expense_date

    def test_post_unpadded_date_is_stored_zero_padded(
        self, auth_client, add_url, profile_url, user_id
    ):
        row = assert_saved(
            auth_client, add_url, profile_url, user_id, valid_form(date="2026-1-5")
        )

        assert row["date"] == "2026-01-05", "Store the value _parse_date() returns"

    @pytest.mark.parametrize(
        "description", ["", "   ", " \t\n "], ids=["empty", "spaces", "whitespace"]
    )
    def test_post_blank_description_is_stored_as_null(
        self, auth_client, add_url, profile_url, user_id, description
    ):
        row = assert_saved(
            auth_client,
            add_url,
            profile_url,
            user_id,
            valid_form(description=description),
        )

        assert row["description"] is None

    def test_post_without_description_field_is_stored_as_null(
        self, auth_client, add_url, profile_url, user_id
    ):
        data = valid_form()
        del data["description"]

        row = assert_saved(auth_client, add_url, profile_url, user_id, data)

        assert row["description"] is None

    @pytest.mark.parametrize(
        "description",
        ["a" * 200, "₹" * 200, "  " + "a" * 200 + "  "],
        ids=["200_ascii", "200_non_ascii", "200_after_trimming"],
    )
    def test_post_description_of_200_characters_is_saved_trimmed(
        self, auth_client, add_url, profile_url, user_id, description
    ):
        row = assert_saved(
            auth_client,
            add_url,
            profile_url,
            user_id,
            valid_form(description=description),
        )

        assert row["description"] == description.strip()

    def test_post_sql_injection_in_description_is_stored_literally(
        self, auth_client, add_url, profile_url, user_id
    ):
        payload = "x'); DROP TABLE expenses; --"
        count_before = len(all_expenses())

        row = assert_saved(
            auth_client,
            add_url,
            profile_url,
            user_id,
            valid_form(description=payload),
        )

        assert row["description"] == payload
        assert len(all_expenses()) == count_before + 1

    @pytest.mark.parametrize("where", ["form", "query_string"])
    def test_post_supplied_user_id_is_ignored(
        self, auth_client, add_url, profile_url, user_id, where
    ):
        other_id = make_user("other@example.com")
        data = valid_form()
        url = add_url
        if where == "form":
            data["user_id"] = str(other_id)
        else:
            url = f"{add_url}?user_id={other_id}"

        response = auth_client.post(url, data=data)

        assert response.status_code == 302
        assert response.headers["Location"] == profile_url
        assert len(expenses_of(user_id)) == 1, "Saved against the signed-in user"
        assert expenses_of(other_id) == []


# ------------------------------------------------------------------ #
# Validation errors                                                   #
# ------------------------------------------------------------------ #


class TestValidationErrors:
    @pytest.mark.parametrize(
        "amount",
        [
            "",
            "   ",
            "0",
            "0.00",
            "-1",
            "-0.01",
            "abc",
            "12abc",
            "1,000",
            "₹100",
            "nan",
            "NaN",
            "inf",
            "-inf",
            "Infinity",
            "1e5",
            "1E2",
            "1_000",
            "0x10",
            "10.555",
            "0.001",
            "1.2.3",
            "100000000",
            "100000000.00",
        ],
    )
    def test_post_invalid_amount_is_rejected(self, auth_client, add_url, amount):
        assert_rejected(auth_client, add_url, valid_form(amount=amount), AMOUNT_ERROR)

    @pytest.mark.parametrize(
        "category",
        ["", "Travel", "food", "FOOD", "Food,Bills", "Food' OR '1'='1"],
    )
    def test_post_unlisted_category_is_rejected(self, auth_client, add_url, category):
        assert_rejected(
            auth_client, add_url, valid_form(category=category), CATEGORY_ERROR
        )

    @pytest.mark.parametrize("category", [" Food", "Food "])
    def test_post_padded_category_is_rejected_as_not_exactly_listed(
        self, auth_client, add_url, category
    ):
        assert_rejected(
            auth_client, add_url, valid_form(category=category), CATEGORY_ERROR
        )

    @pytest.mark.parametrize(
        "expense_date",
        [
            "",
            "2026-02-30",
            "2026-02-29",
            "2026-04-31",
            "2026-13-01",
            "2026-00-10",
            "26-01-05",
            "05-01-2026",
            "2026/01/05",
            "20260105",
            "2026-01-05T10:00",
            "today",
        ],
    )
    def test_post_invalid_date_is_rejected(self, auth_client, add_url, expense_date):
        assert_rejected(auth_client, add_url, valid_form(date=expense_date), DATE_ERROR)

    @pytest.mark.parametrize("length", [201, 5000])
    def test_post_overlong_description_is_rejected(self, auth_client, add_url, length):
        assert_rejected(
            auth_client,
            add_url,
            valid_form(description="a" * length),
            DESCRIPTION_ERROR,
        )

    @pytest.mark.parametrize(
        "missing, message",
        [("amount", AMOUNT_ERROR), ("category", CATEGORY_ERROR), ("date", DATE_ERROR)],
    )
    def test_post_missing_required_field_is_rejected(
        self, auth_client, add_url, missing, message
    ):
        data = valid_form()
        del data[missing]

        assert_rejected(auth_client, add_url, data, message)

    @pytest.mark.parametrize(
        "overrides, message",
        [
            (
                {"amount": "x", "category": "x", "date": "x", "description": "a" * 201},
                AMOUNT_ERROR,
            ),
            ({"category": "x", "date": "x", "description": "a" * 201}, CATEGORY_ERROR),
            ({"date": "x", "description": "a" * 201}, DATE_ERROR),
        ],
        ids=["amount_first", "category_second", "date_third"],
    )
    def test_post_several_errors_shows_only_the_first_in_field_order(
        self, auth_client, add_url, overrides, message
    ):
        assert_rejected(auth_client, add_url, valid_form(**overrides), message)

    @pytest.mark.parametrize(
        "overrides, message",
        [
            ({"amount": "10.555"}, AMOUNT_ERROR),
            ({"category": ""}, CATEGORY_ERROR),
            ({"date": "2026-02-30"}, DATE_ERROR),
            ({"description": "a" * 201}, DESCRIPTION_ERROR),
        ],
        ids=["amount", "category", "date", "description"],
    )
    def test_post_error_keeps_submitted_values_in_the_form(
        self, auth_client, add_url, overrides, message
    ):
        data = valid_form(
            amount="42.10",
            category="Shopping",
            date="2026-03-04",
            description="Blue shoes",
        )
        data.update(overrides)

        page = assert_rejected(auth_client, add_url, data, message)

        assert form_values(page) == data, "The form should keep what was typed"

    def test_post_error_escapes_the_echoed_description(self, auth_client, add_url):
        payload = '"><script>alert(1)</script>'

        response = auth_client.post(
            add_url, data=valid_form(amount="0", description=payload)
        )

        assert response.status_code == 400
        assert "<script>alert(1)" not in response.get_data(as_text=True)
        assert form_values(parse(response))["description"] == payload


# ------------------------------------------------------------------ #
# Profile page                                                        #
# ------------------------------------------------------------------ #


class TestProfilePage:
    @pytest.mark.parametrize("has_expenses", [False, True], ids=["none", "some"])
    def test_profile_add_expense_link_opens_the_form(
        self, auth_client, add_url, profile_url, user_id, has_expenses
    ):
        if has_expenses:
            db.create_expense(user_id, 10.0, "Food", date.today().isoformat(), "Tea")

        page = parse(auth_client.get(profile_url))

        links = [
            a
            for a in card(page, "Recent Transactions").find_all("a")
            if a.text == "Add expense"
        ]
        assert [a.attrs.get("href") for a in links] == [add_url]
        opened = auth_client.get(links[0].attrs["href"])
        assert opened.status_code == 200
        assert parse(opened).find_all("input", name="amount")

    def test_success_message_shows_once_and_not_as_an_error(
        self, auth_client, add_url, profile_url
    ):
        response = auth_client.post(add_url, data=valid_form(), follow_redirects=True)

        assert response.status_code == 200
        assert response.request.path == profile_url
        page = parse(response)
        messages = success_elements(page)
        assert len(messages) == 1, "The success message should appear exactly once"
        message = messages[0]
        assert message.attrs.get("role") != "alert"
        assert not {"auth-error", "filter-error"} & set(message.classes)
        assert message not in list(filter_card(page).walk())
        order = list(page.walk())
        assert order.index(message) < order.index(filter_card(page)), "At the top"

        reloaded = parse(auth_client.get(profile_url))
        assert not success_elements(reloaded), "Gone after a refresh"

    def test_new_expense_appears_in_transactions_totals_and_breakdown(
        self, auth_client, add_url, profile_url, user_id
    ):
        today = date.today()
        db.create_expense(user_id, 100.0, "Food", today.isoformat(), "Earlier")

        response = auth_client.post(
            add_url,
            data=valid_form(amount="300", category="Bills", description="Water bill"),
            follow_redirects=True,
        )

        page = parse(response)
        assert [
            today.strftime("%d %b %Y"),
            "Water bill",
            "Bills",
            "₹300.00",
            "Edit Delete",
        ] in transaction_rows(page)
        assert stat(page, "Total spent") == "₹400.00"
        assert stat(page, "Transactions") == "2"
        assert stat(page, "Top category") == "Bills"
        assert category_rows(page) == ["Bills ₹300.00 75%", "Food ₹100.00 25%"]

    def test_refreshing_profile_does_not_add_the_expense_again(
        self, auth_client, add_url, profile_url, user_id
    ):
        auth_client.post(add_url, data=valid_form(), follow_redirects=True)

        for _ in range(2):
            page = parse(auth_client.get(profile_url))

        assert len(expenses_of(user_id)) == 1
        assert len(transaction_rows(page)) == 1
        assert stat(page, "Transactions") == "1"

    def test_expense_without_description_shows_a_dash(self, auth_client, add_url):
        response = auth_client.post(
            add_url, data=valid_form(description=""), follow_redirects=True
        )

        [row] = transaction_rows(parse(response))
        assert row[1] == "—"

    def test_script_in_description_is_shown_as_plain_text(self, auth_client, add_url):
        payload = "<script>alert(1)</script>"

        response = auth_client.post(
            add_url, data=valid_form(description=payload), follow_redirects=True
        )

        body = response.get_data(as_text=True)
        assert payload not in body, "The description must be escaped"
        assert "&lt;script&gt;alert(1)&lt;/script&gt;" in body
        [row] = transaction_rows(parse(response))
        assert row[1] == payload

    def test_expense_never_appears_on_another_users_profile(
        self, app, auth_client, add_url, profile_url
    ):
        make_user("other@example.com")
        other_client = app.test_client()
        sign_in(other_client, app, "other@example.com")

        auth_client.post(
            add_url,
            data=valid_form(amount="777.77", description="Private purchase"),
        )
        response = other_client.get(profile_url)

        assert response.status_code == 200
        body = response.get_data(as_text=True)
        assert "Private purchase" not in body
        assert "777.77" not in body
        page = parse(response)
        assert stat(page, "Total spent") == "₹0.00"
        assert stat(page, "Transactions") == "0"

    def test_invalid_date_range_error_stays_in_the_filter_card(self, auth_client, app):
        url = path_for(app, "profile", date_from="2026-05-10", date_to="2026-05-01")

        page = parse(auth_client.get(url))

        alerts = filter_card(page).find_all(role="alert")
        assert [a.text for a in alerts] == [RANGE_ERROR]
        assert not success_elements(page)

    def test_filter_card_does_not_show_the_success_message(
        self, auth_client, app, add_url
    ):
        auth_client.post(add_url, data=valid_form())
        url = path_for(app, "profile", date_from="2026-05-10", date_to="2026-05-01")

        page = parse(auth_client.get(url))

        assert len(success_elements(page)) == 1
        filters = filter_card(page)
        assert SUCCESS_MESSAGE not in filters.text
        assert [a.text for a in filters.find_all(role="alert")] == [RANGE_ERROR]

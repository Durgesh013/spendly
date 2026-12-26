"""Tests for Step 8, Edit Expense, written from .claude/specs/08-edit-expense.md.

Field rules and error messages come from .claude/specs/07-add-expense.md.
The `app` fixture (conftest.py) gives each test a fresh seeded temporary
database, and `client` comes from pytest-flask.
"""

import importlib
from contextlib import closing
from datetime import date
from html.parser import HTMLParser

import pytest
from flask import url_for

from database import db, queries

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
SUCCESS_MESSAGE = "Expense updated."

FIELDS = ("amount", "category", "date", "description")
PASSWORD = "password123"
CREATED_AT = "2020-01-02 03:04:05"

# Larger ids than SQLite's 64-bit integers can hold are included on purpose.
MISSING_IDS = [0, 999999, 2**63 - 1, 2**63, 99999999999999999999]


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


def expense_form(page):
    forms = [f for f in page.find_all("form") if f.find_all(name="amount")]
    assert len(forms) == 1, "Expected exactly one expense form"
    return forms[0]


def form_values(page):
    """Return what the expense form currently holds."""
    form = expense_form(page)
    selected = [
        option.attrs.get("value")
        for option in form.find("select", name="category").find_all("option")
        if "selected" in option.attrs
    ]
    if form.find_all("input", name="description"):
        description = form.find("input", name="description").attrs.get("value") or ""
    else:
        description = form.find("textarea", name="description").raw_text().strip()
    return {
        "amount": form.find("input", name="amount").attrs.get("value") or "",
        "category": selected[0] if selected else "",
        "date": form.find("input", name="date").attrs.get("value") or "",
        "description": description,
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
    """Return the cells of each row in Recent Transactions."""
    rows = card(page, "Recent Transactions").find_all("tr")
    return [row.find_all("td") for row in rows if row.find_all("td")]


def row_details(page):
    """Return each row as (date, description, category, amount)."""
    return [tuple(cell.text for cell in row[:4]) for row in transaction_rows(page)]


def stat(page, label):
    for term in page.find_all("dt"):
        if term.text == label:
            return term.parent.find("dd").text
    raise AssertionError(f"No stat labelled {label!r}")


def category_rows(page):
    return [item.text for item in card(page, "By Category").find_all("li")]


def accessible_name(page, node):
    labelled_by = (node.attrs.get("aria-labelledby") or "").split()
    if labelled_by:
        return " ".join(page.find(id=ref).text for ref in labelled_by)
    return node.attrs.get("aria-label") or node.text or node.attrs.get("title") or ""


def success_elements(page, message=SUCCESS_MESSAGE):
    """Return the innermost elements that show a flashed message."""
    return [
        node
        for node in page.walk()
        if node.text == message
        and not any(
            isinstance(child, Node) and child.text == message for child in node.children
        )
    ]


# ------------------------------------------------------------------ #
# App and database helpers                                            #
# ------------------------------------------------------------------ #


def path_for(app, endpoint, **values):
    with app.test_request_context():
        return url_for(endpoint, **values)


def edit_path(app, expense_id):
    return path_for(app, "edit_expense", id=expense_id)


def make_user(email, name="Test User"):
    return db.create_user(name, email, PASSWORD)


def sign_in(client, app, email):
    response = client.post(
        path_for(app, "login"), data={"email": email, "password": PASSWORD}
    )
    assert response.status_code == 302, "Sign-in during test setup failed"


def make_expense(
    user_id,
    amount=450.0,
    category="Food",
    expense_date="2026-03-04",
    description="Groceries",
):
    """Save an expense with an old created_at, so that any rewrite of it shows."""
    expense_id = db.create_expense(user_id, amount, category, expense_date, description)
    with closing(db.get_db()) as conn, conn:
        conn.execute(
            "UPDATE expenses SET created_at = ? WHERE id = ?", (CREATED_AT, expense_id)
        )
    return expense_id


def all_expenses():
    with closing(db.get_db()) as conn:
        return [dict(row) for row in conn.execute("SELECT * FROM expenses ORDER BY id")]


def expense_row(expense_id):
    [row] = [row for row in all_expenses() if row["id"] == expense_id]
    return row


def delete_expense_row(expense_id):
    with closing(db.get_db()) as conn, conn:
        conn.execute("DELETE FROM expenses WHERE id = ?", (expense_id,))


def delete_user(user_id):
    with closing(db.get_db()) as conn, conn:
        conn.execute("DELETE FROM expenses WHERE user_id = ?", (user_id,))
        conn.execute("DELETE FROM users WHERE id = ?", (user_id,))


def new_details(**overrides):
    """A valid submission that differs from make_expense() in all four fields."""
    form = {
        "amount": "899.99",
        "category": "Bills",
        "date": "2026-04-15",
        "description": "Electricity",
    }
    form.update(overrides)
    return form


@pytest.fixture
def user_id(app):
    return make_user("owner@example.com", "Owner")


@pytest.fixture
def auth_client(client, app, user_id):
    sign_in(client, app, "owner@example.com")
    return client


@pytest.fixture
def expense_id(user_id):
    return make_expense(user_id)


@pytest.fixture
def other_expense_id(app):
    other_id = make_user("other@example.com", "Other Person")
    return make_expense(
        other_id,
        amount=777.77,
        category="Health",
        expense_date="2026-02-11",
        description="Private purchase",
    )


@pytest.fixture
def edit_url(app, expense_id):
    return edit_path(app, expense_id)


@pytest.fixture
def profile_url(app):
    return path_for(app, "profile")


def assert_redirects_to_login(app, response):
    assert response.status_code == 302, "Expected a redirect to sign in"
    assert response.headers["Location"] == path_for(app, "login")


def assert_rejected(client, edit_url, data, message):
    """Post data and check the spec's response to an invalid submission."""
    before = all_expenses()

    response = client.post(edit_url, data=data)

    assert response.status_code == 400, f"Expected 400 for {data!r}"
    page = parse(response)
    alerts = [node.text for node in page.find_all(role="alert")]
    assert alerts == [message], f"Expected only {message!r}, got {alerts!r}"
    assert all_expenses() == before, "A rejected submission must change nothing"
    return page


def assert_updated(client, edit_url, profile_url, expense_id, data):
    """Post data, check only the target row could change, and return that row."""
    before = all_expenses()

    response = client.post(edit_url, data=data)

    assert response.status_code == 302, f"Expected a redirect for {data!r}"
    assert response.headers["Location"] == profile_url
    after = all_expenses()
    assert [row["id"] for row in after] == [row["id"] for row in before]
    for old, new in zip(before, after):
        if old["id"] != expense_id:
            assert new == old, "Other expenses must not change"
        else:
            for column in ("id", "user_id", "created_at"):
                assert new[column] == old[column], f"{column} must never change"
    return expense_row(expense_id)


# ------------------------------------------------------------------ #
# Database layer                                                      #
# ------------------------------------------------------------------ #


class TestDatabaseHelpers:
    def test_get_expense_returns_the_owners_saved_details(self, user_id, expense_id):
        expense = db.get_expense(expense_id, user_id)

        assert expense is not None, "The owner should get the expense"
        fields = ("id", "amount", "category", "date", "description")
        assert {field: expense[field] for field in fields} == {
            "id": expense_id,
            "amount": 450.0,
            "category": "Food",
            "date": "2026-03-04",
            "description": "Groceries",
        }

    def test_get_expense_returns_none_for_another_user_or_missing_id(
        self, user_id, other_expense_id
    ):
        assert db.get_expense(other_expense_id, user_id) is None
        assert db.get_expense(999999, user_id) is None

    def test_update_expense_changes_only_the_four_fields_and_returns_true(
        self, user_id, expense_id, other_expense_id
    ):
        before = expense_row(expense_id)
        other_before = expense_row(other_expense_id)

        result = db.update_expense(
            expense_id, user_id, 12.5, "Other", "2026-05-06", None
        )

        assert result is True
        assert expense_row(expense_id) == {
            **before,
            "amount": 12.5,
            "category": "Other",
            "date": "2026-05-06",
            "description": None,
        }
        assert expense_row(other_expense_id) == other_before

    @pytest.mark.parametrize("target", ["another_users", "missing"])
    def test_update_expense_returns_false_and_changes_nothing_when_no_row_matches(
        self, user_id, other_expense_id, target
    ):
        target_id = other_expense_id if target == "another_users" else 999999
        before = all_expenses()

        result = db.update_expense(
            target_id, user_id, 1.0, "Other", "2026-05-06", "Hijacked"
        )

        assert result is False
        assert all_expenses() == before

    def test_recent_transactions_include_each_expense_id(self, user_id):
        older = make_expense(user_id, expense_date="2026-01-01")
        newer = make_expense(user_id, expense_date="2026-02-01")

        transactions = queries.get_recent_transactions(user_id)

        assert [item["id"] for item in transactions] == [newer, older]


# ------------------------------------------------------------------ #
# Auth guard                                                          #
# ------------------------------------------------------------------ #


class TestSignedOutOrDeleted:
    def test_get_signed_out_redirects_to_login(self, client, app, edit_url):
        before = all_expenses()

        response = client.get(edit_url)

        assert_redirects_to_login(app, response)
        assert "Groceries" not in response.get_data(as_text=True)
        assert all_expenses() == before

    @pytest.mark.parametrize(
        "data",
        [new_details(), new_details(amount="abc"), {}],
        ids=["valid", "invalid", "empty"],
    )
    def test_post_signed_out_redirects_to_login_and_changes_nothing(
        self, client, app, edit_url, data
    ):
        before = all_expenses()

        response = client.post(edit_url, data=data)

        assert_redirects_to_login(app, response)
        assert all_expenses() == before

    @pytest.mark.parametrize("method", ["GET", "POST"])
    @pytest.mark.parametrize("missing_id", MISSING_IDS)
    def test_signed_out_missing_id_redirects_to_login_rather_than_404(
        self, client, app, method, missing_id
    ):
        before = all_expenses()

        response = client.open(
            edit_path(app, missing_id), method=method, data=new_details()
        )

        assert_redirects_to_login(app, response)
        assert all_expenses() == before

    @pytest.mark.parametrize("method", ["GET", "POST"])
    def test_after_logout_redirects_to_login_and_changes_nothing(
        self, auth_client, app, edit_url, method
    ):
        auth_client.get(path_for(app, "logout"))
        before = all_expenses()

        response = auth_client.open(edit_url, method=method, data=new_details())

        assert_redirects_to_login(app, response)
        assert all_expenses() == before

    @pytest.mark.parametrize("method", ["GET", "POST"])
    @pytest.mark.parametrize("target", ["former_own", "another_users"])
    def test_deleted_account_redirects_to_login_and_changes_nothing(
        self,
        auth_client,
        app,
        user_id,
        expense_id,
        other_expense_id,
        method,
        target,
    ):
        delete_user(user_id)
        target_id = expense_id if target == "former_own" else other_expense_id
        before = all_expenses()

        response = auth_client.open(
            edit_path(app, target_id), method=method, data=new_details()
        )

        assert_redirects_to_login(app, response)
        assert all_expenses() == before


class TestNotFound:
    def test_get_another_users_expense_gives_404_without_its_details(
        self, auth_client, app, other_expense_id
    ):
        before = all_expenses()

        response = auth_client.get(edit_path(app, other_expense_id))

        assert response.status_code == 404
        body = response.get_data(as_text=True)
        assert "Private purchase" not in body
        assert "777.77" not in body
        assert all_expenses() == before

    @pytest.mark.parametrize(
        "data",
        [new_details(), new_details(amount="abc"), {}],
        ids=["valid", "invalid", "empty"],
    )
    def test_post_another_users_expense_gives_404_and_changes_nothing(
        self, auth_client, app, other_expense_id, data
    ):
        before = all_expenses()

        response = auth_client.post(edit_path(app, other_expense_id), data=data)

        assert response.status_code == 404, "Ownership is checked before the form"
        assert "Private purchase" not in response.get_data(as_text=True)
        assert all_expenses() == before

    def test_seeded_demo_expense_is_not_reachable_by_another_account(
        self, auth_client, app
    ):
        demo_row = all_expenses()[0]

        response = auth_client.post(edit_path(app, demo_row["id"]), data=new_details())

        assert response.status_code == 404
        assert expense_row(demo_row["id"]) == demo_row

    @pytest.mark.parametrize("missing_id", MISSING_IDS)
    def test_get_missing_or_oversized_id_gives_404(self, auth_client, app, missing_id):
        response = auth_client.get(edit_path(app, missing_id))

        assert response.status_code == 404

    @pytest.mark.parametrize(
        "data",
        [new_details(), new_details(amount="abc")],
        ids=["valid", "invalid"],
    )
    @pytest.mark.parametrize("missing_id", MISSING_IDS)
    def test_post_missing_or_oversized_id_gives_404_and_changes_nothing(
        self, auth_client, app, expense_id, missing_id, data
    ):
        before = all_expenses()

        response = auth_client.post(edit_path(app, missing_id), data=data)

        assert response.status_code == 404
        assert all_expenses() == before

    @pytest.mark.parametrize("method", ["GET", "POST"])
    def test_missing_and_another_users_expense_give_the_same_404(
        self, auth_client, app, other_expense_id, method
    ):
        missing = auth_client.open(
            edit_path(app, 999999), method=method, data=new_details()
        )
        not_owned = auth_client.open(
            edit_path(app, other_expense_id), method=method, data=new_details()
        )

        assert missing.status_code == not_owned.status_code == 404
        assert missing.data == not_owned.data, "Must not reveal which ids exist"

    def test_post_expense_deleted_after_the_check_gives_404(
        self, auth_client, app, edit_url, expense_id, monkeypatch
    ):
        app_module = importlib.import_module(app.import_name)
        real_get_expense = app_module.get_expense
        checked = []

        def get_then_delete(*args, **kwargs):
            expense = real_get_expense(*args, **kwargs)
            delete_expense_row(expense_id)
            checked.append(expense)
            return expense

        monkeypatch.setattr(app_module, "get_expense", get_then_delete)

        response = auth_client.post(edit_url, data=new_details())

        assert checked and checked[0] is not None, "The expense existed when checked"
        assert response.status_code == 404
        assert expense_id not in [row["id"] for row in all_expenses()]


# ------------------------------------------------------------------ #
# The form                                                            #
# ------------------------------------------------------------------ #


class TestEditForm:
    def test_get_own_expense_shows_the_saved_details(self, auth_client, edit_url):
        before = all_expenses()

        response = auth_client.get(edit_url)

        assert response.status_code == 200
        page = parse(response)
        assert form_values(page) == {
            "amount": "450.00",
            "category": "Food",
            "date": "2026-03-04",
            "description": "Groceries",
        }
        assert not page.find_all(role="alert"), "A fresh form has no error"
        assert all_expenses() == before, "Opening the form changes nothing"

    @pytest.mark.parametrize(
        "amount, shown",
        [
            (450.0, "450.00"),
            (0.01, "0.01"),
            (0.1, "0.10"),
            (7.0, "7.00"),
            (1234567.5, "1234567.50"),
            (99999999.99, "99999999.99"),
            (1e-05, "0.00"),
        ],
    )
    def test_get_fills_amount_with_exactly_two_decimal_places(
        self, auth_client, app, user_id, amount, shown
    ):
        expense_id = make_expense(user_id, amount=amount)

        page = parse(auth_client.get(edit_path(app, expense_id)))

        assert form_values(page)["amount"] == shown

    def test_get_null_description_is_an_empty_field(self, auth_client, app, user_id):
        expense_id = make_expense(user_id, description=None)

        response = auth_client.get(edit_path(app, expense_id))

        page = parse(response)
        assert form_values(page)["description"] == ""
        assert "None" not in expense_form(page).text
        assert not [n for n in page.walk() if n.attrs.get("value") == "None"]

    @pytest.mark.parametrize("category", SPEC_CATEGORIES)
    def test_get_offers_seven_categories_with_the_saved_one_selected(
        self, auth_client, app, user_id, category
    ):
        expense_id = make_expense(user_id, category=category)

        page = parse(auth_client.get(edit_path(app, expense_id)))

        options = expense_form(page).find("select", name="category").find_all("option")
        values = [o.attrs.get("value", o.text) for o in options]
        assert [value for value in values if value] == list(SPEC_CATEGORIES)
        assert [o.attrs.get("value") for o in options if "selected" in o.attrs] == [
            category
        ]

    def test_form_posts_to_itself_with_save_button_and_cancel_link(
        self, auth_client, edit_url, profile_url
    ):
        page = parse(auth_client.get(edit_url))

        form = expense_form(page)
        assert form.attrs.get("method", "").lower() == "post"
        assert form.attrs.get("action", "") in ("", edit_url)
        assert any(b.text == "Save changes" for b in form.find_all("button"))
        cancel = [a for a in page.find_all("a") if a.text == "Cancel"]
        assert [a.attrs.get("href") for a in cancel] == [profile_url]

    def test_following_cancel_returns_to_profile_and_changes_nothing(
        self, auth_client, edit_url
    ):
        page = parse(auth_client.get(edit_url))
        before = all_expenses()
        [cancel] = [a for a in page.find_all("a") if a.text == "Cancel"]

        response = auth_client.get(cancel.attrs["href"])

        assert response.status_code == 200
        assert card(parse(response), "Recent Transactions")
        assert all_expenses() == before

    @pytest.mark.parametrize("field", FIELDS)
    def test_every_field_has_a_label(self, auth_client, edit_url, field):
        page = parse(auth_client.get(edit_url))

        [control] = [
            n
            for n in expense_form(page).find_all(name=field)
            if n.tag in ("input", "select", "textarea")
        ]
        assert control.attrs.get("id"), f"{field} needs an id for its label"
        labels = page.find_all("label", **{"for": control.attrs["id"]})
        assert len(labels) == 1 and labels[0].text, f"{field} needs a label"

    def test_form_page_uses_shared_layout_rupees_and_no_inline_styles(
        self, auth_client, app, edit_url
    ):
        response = auth_client.get(edit_url)
        page = parse(response)
        body = response.get_data(as_text=True)

        stylesheet = path_for(app, "static", filename="css/style.css")
        assert page.find_all("link", href=stylesheet), "Should extend base.html"
        assert "₹" in body, "Currency should be shown as rupees"
        assert "£" not in body and "$" not in body
        assert not page.find_all("style"), "No <style> blocks"
        assert not [n for n in page.walk() if "style" in n.attrs], "No inline styles"

    def test_script_in_saved_description_is_escaped_in_the_form(
        self, auth_client, app, user_id
    ):
        payload = '"><script>alert(1)</script>'
        expense_id = make_expense(user_id, description=payload)

        response = auth_client.get(edit_path(app, expense_id))

        assert "<script>alert(1)" not in response.get_data(as_text=True)
        assert form_values(parse(response))["description"] == payload


# ------------------------------------------------------------------ #
# Successful submission                                               #
# ------------------------------------------------------------------ #


class TestValidSubmission:
    def test_post_changes_all_four_fields_of_only_that_expense(
        self,
        auth_client,
        edit_url,
        profile_url,
        user_id,
        expense_id,
        other_expense_id,
    ):
        make_expense(user_id, description="Sibling expense")
        before = expense_row(expense_id)

        row = assert_updated(
            auth_client, edit_url, profile_url, expense_id, new_details()
        )

        assert row == {
            **before,
            "amount": pytest.approx(899.99),
            "category": "Bills",
            "date": "2026-04-15",
            "description": "Electricity",
        }

    @pytest.mark.parametrize(
        "saved",
        [
            {},
            {"description": None},
            {"amount": 99999999.99, "category": "Other"},
            {"amount": 0.01, "expense_date": "2099-12-31"},
            {"description": "a" * 200},
        ],
        ids=["typical", "no_description", "largest", "smallest_future", "long_text"],
    )
    def test_post_saving_without_changes_leaves_the_expense_as_it_was(
        self, auth_client, app, profile_url, user_id, saved
    ):
        expense_id = make_expense(user_id, **saved)
        url = edit_path(app, expense_id)
        before = expense_row(expense_id)
        unchanged = form_values(parse(auth_client.get(url)))

        row = assert_updated(auth_client, url, profile_url, expense_id, unchanged)

        assert row == before

    @pytest.mark.parametrize(
        "field, value, stored",
        [
            ("amount", "0.01", 0.01),
            ("amount", "12.5", 12.5),
            ("amount", "99999999.99", 99999999.99),
            ("category", "Entertainment", "Entertainment"),
            ("date", "2099-12-31", "2099-12-31"),
            ("date", "2028-02-29", "2028-02-29"),
            ("date", "2026-1-5", "2026-01-05"),
            ("description", "a" * 200, "a" * 200),
            ("description", "  " + "₹" * 200 + "  ", "₹" * 200),
        ],
        ids=[
            "smallest_amount",
            "one_decimal",
            "largest_amount",
            "category",
            "future_date",
            "leap_day",
            "unpadded_date",
            "200_characters",
            "200_after_trimming",
        ],
    )
    def test_post_value_within_the_rules_is_saved(
        self, auth_client, edit_url, profile_url, expense_id, field, value, stored
    ):
        row = assert_updated(
            auth_client,
            edit_url,
            profile_url,
            expense_id,
            new_details(**{field: value}),
        )

        assert row[field] == stored

    @pytest.mark.parametrize(
        "description", ["", "   ", " \t\n "], ids=["empty", "spaces", "whitespace"]
    )
    def test_post_blank_description_is_stored_as_null(
        self, auth_client, edit_url, profile_url, expense_id, description
    ):
        row = assert_updated(
            auth_client,
            edit_url,
            profile_url,
            expense_id,
            new_details(description=description),
        )

        assert row["description"] is None

    def test_post_without_description_field_is_stored_as_null(
        self, auth_client, edit_url, profile_url, expense_id
    ):
        data = new_details()
        del data["description"]

        row = assert_updated(auth_client, edit_url, profile_url, expense_id, data)

        assert row["description"] is None

    def test_post_sql_injection_in_description_is_stored_literally(
        self, auth_client, edit_url, profile_url, expense_id
    ):
        payload = "x', user_id = 1 WHERE 1=1; DROP TABLE expenses; --"

        row = assert_updated(
            auth_client,
            edit_url,
            profile_url,
            expense_id,
            new_details(description=payload),
        )

        assert row["description"] == payload

    @pytest.mark.parametrize("where", ["form", "query_string"])
    def test_post_supplied_ids_and_created_at_are_ignored(
        self,
        auth_client,
        edit_url,
        profile_url,
        expense_id,
        other_expense_id,
        where,
    ):
        extra = {
            "id": str(other_expense_id),
            "user_id": str(expense_row(other_expense_id)["user_id"]),
            "created_at": "1999-01-01 00:00:00",
        }
        data = new_details()
        url = edit_url
        if where == "form":
            data.update(extra)
        else:
            query = "&".join(
                f"{key}={value.replace(' ', '+')}" for key, value in extra.items()
            )
            url = f"{edit_url}?{query}"

        # assert_updated checks id, user_id, created_at and every other row.
        row = assert_updated(auth_client, url, profile_url, expense_id, data)

        assert row["description"] == "Electricity"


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
            "abc",
            "12abc",
            "1,000",
            "₹100",
            "nan",
            "inf",
            "1e5",
            "1_000",
            "10.555",
            "1.2.3",
            "100000000",
        ],
    )
    def test_post_invalid_amount_is_rejected(self, auth_client, edit_url, amount):
        assert_rejected(auth_client, edit_url, new_details(amount=amount), AMOUNT_ERROR)

    @pytest.mark.parametrize(
        "category", ["", "Travel", "food", " Food", "Food ", "Food' OR '1'='1"]
    )
    def test_post_unlisted_category_is_rejected(self, auth_client, edit_url, category):
        assert_rejected(
            auth_client, edit_url, new_details(category=category), CATEGORY_ERROR
        )

    @pytest.mark.parametrize(
        "expense_date",
        [
            "",
            "2026-02-30",
            "2026-02-29",
            "2026-13-01",
            "05-01-2026",
            "2026/01/05",
            "20260105",
            "2026-01-05T10:00",
            "today",
        ],
    )
    def test_post_invalid_date_is_rejected(self, auth_client, edit_url, expense_date):
        assert_rejected(
            auth_client, edit_url, new_details(date=expense_date), DATE_ERROR
        )

    @pytest.mark.parametrize("length", [201, 5000])
    def test_post_overlong_description_is_rejected(self, auth_client, edit_url, length):
        assert_rejected(
            auth_client,
            edit_url,
            new_details(description="a" * length),
            DESCRIPTION_ERROR,
        )

    @pytest.mark.parametrize(
        "missing, message",
        [("amount", AMOUNT_ERROR), ("category", CATEGORY_ERROR), ("date", DATE_ERROR)],
    )
    def test_post_missing_required_field_is_rejected(
        self, auth_client, edit_url, missing, message
    ):
        data = new_details()
        del data[missing]

        assert_rejected(auth_client, edit_url, data, message)

    def test_post_with_no_fields_is_rejected_with_the_amount_error(
        self, auth_client, edit_url
    ):
        assert_rejected(auth_client, edit_url, {}, AMOUNT_ERROR)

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
        self, auth_client, edit_url, overrides, message
    ):
        assert_rejected(auth_client, edit_url, new_details(**overrides), message)

    @pytest.mark.parametrize(
        "overrides, message",
        [
            ({"amount": "10.555"}, AMOUNT_ERROR),
            ({"amount": ""}, AMOUNT_ERROR),
            ({"date": "2026-02-30"}, DATE_ERROR),
            ({"date": ""}, DATE_ERROR),
            ({"description": "a" * 201}, DESCRIPTION_ERROR),
            ({"amount": "0", "description": ""}, AMOUNT_ERROR),
        ],
        ids=[
            "bad_amount",
            "blank_amount",
            "bad_date",
            "blank_date",
            "long_description",
            "cleared_description",
        ],
    )
    def test_post_error_shows_submitted_values_not_saved_ones(
        self, auth_client, edit_url, profile_url, overrides, message
    ):
        data = new_details(**overrides)

        page = assert_rejected(auth_client, edit_url, data, message)

        assert form_values(page) == data, "The form should keep what was typed"
        assert expense_form(page).attrs.get("action", "") in ("", edit_url)
        assert any(b.text == "Save changes" for b in page.find_all("button"))
        assert [a.attrs.get("href") for a in page.find_all("a") if a.text == "Cancel"]

    def test_post_category_error_does_not_restore_the_saved_category(
        self, auth_client, edit_url
    ):
        data = new_details(category="Travel")

        page = assert_rejected(auth_client, edit_url, data, CATEGORY_ERROR)

        values = form_values(page)
        assert values["category"] == "", "Saved category must not be reselected"
        assert {key: values[key] for key in ("amount", "date", "description")} == {
            "amount": "899.99",
            "date": "2026-04-15",
            "description": "Electricity",
        }

    def test_post_error_escapes_the_echoed_description(self, auth_client, edit_url):
        payload = '"><script>alert(1)</script>'

        response = auth_client.post(
            edit_url, data=new_details(amount="0", description=payload)
        )

        assert response.status_code == 400
        assert "<script>alert(1)" not in response.get_data(as_text=True)
        assert form_values(parse(response))["description"] == payload


# ------------------------------------------------------------------ #
# Profile page                                                        #
# ------------------------------------------------------------------ #


class TestProfilePage:
    @pytest.mark.parametrize(
        "descriptions",
        [("Groceries", "Metro card"), (None, None)],
        ids=["described", "undescribed"],
    )
    def test_every_row_has_an_edit_link_named_for_its_expense(
        self, auth_client, app, profile_url, user_id, descriptions
    ):
        first = make_expense(
            user_id,
            amount=111.0,
            category="Food",
            expense_date="2026-03-02",
            description=descriptions[0],
        )
        second = make_expense(
            user_id,
            amount=222.0,
            category="Transport",
            expense_date="2026-03-01",
            description=descriptions[1],
        )

        page = parse(auth_client.get(profile_url))

        rows = transaction_rows(page)
        assert len(rows) == 2
        names = []
        expected = [
            (first, ("111.00", "Food", "02 Mar", descriptions[0])),
            (second, ("222.00", "Transport", "01 Mar", descriptions[1])),
        ]
        for cells, (expense_id, identifiers) in zip(rows, expected):
            links = cells[-1].find_all("a")
            assert [a.attrs.get("href") for a in links] == [
                edit_path(app, expense_id),
                path_for(app, "delete_expense", id=expense_id),
            ]
            name = accessible_name(page, links[0])
            assert "Edit" in name
            assert any(part and part in name for part in identifiers), name
            names.append(name)
        assert len(set(names)) == 2, "Each Edit link needs its own accessible name"

    def test_edit_link_opens_that_expenses_form(
        self, auth_client, profile_url, expense_id, user_id
    ):
        make_expense(user_id, amount=5.0, description="Another one")
        page = parse(auth_client.get(profile_url))
        [cells] = [r for r in transaction_rows(page) if r[1].text == "Groceries"]

        response = auth_client.get(cells[-1].find("a").attrs["href"])

        assert response.status_code == 200
        assert form_values(parse(response))["description"] == "Groceries"

    def test_new_last_column_has_a_readable_header(
        self, auth_client, profile_url, expense_id
    ):
        page = parse(auth_client.get(profile_url))

        table = card(page, "Recent Transactions").find("table")
        headers = table.find_all("th")
        [cells] = transaction_rows(page)
        assert len(headers) == len(cells) == 5
        assert accessible_name(page, headers[-1]).strip(), "Header needs a name"
        assert headers[-1].attrs.get("aria-hidden") != "true"

    def test_success_message_shows_once_and_not_as_an_error(
        self, auth_client, edit_url, profile_url
    ):
        response = auth_client.post(edit_url, data=new_details(), follow_redirects=True)

        assert response.status_code == 200
        assert response.request.path == profile_url
        page = parse(response)
        messages = success_elements(page)
        assert len(messages) == 1, "The success message should appear exactly once"
        assert messages[0].attrs.get("role") != "alert"
        assert not {"auth-error", "filter-error"} & set(messages[0].classes)
        assert SUCCESS_MESSAGE not in filter_card(page).text
        assert not success_elements(parse(auth_client.get(profile_url)))

    def test_updated_details_are_reflected_in_list_totals_and_breakdown(
        self, auth_client, edit_url, profile_url, user_id, expense_id
    ):
        make_expense(
            user_id,
            amount=100.0,
            category="Transport",
            expense_date="2026-03-01",
            description="Bus",
        )

        response = auth_client.post(
            edit_url,
            data=new_details(amount="300", description="Water bill"),
            follow_redirects=True,
        )

        page = parse(response)
        assert row_details(page) == [
            ("15 Apr 2026", "Water bill", "Bills", "₹300.00"),
            ("01 Mar 2026", "Bus", "Transport", "₹100.00"),
        ]
        assert stat(page, "Total spent") == "₹400.00"
        assert stat(page, "Transactions") == "2"
        assert stat(page, "Top category") == "Bills"
        assert category_rows(page) == ["Bills ₹300.00 75%", "Transport ₹100.00 25%"]

    def test_clearing_the_description_shows_a_dash(self, auth_client, edit_url):
        response = auth_client.post(
            edit_url, data=new_details(description=""), follow_redirects=True
        )

        [row] = row_details(parse(response))
        assert row[1] == "—"

    def test_script_in_description_is_shown_as_plain_text(self, auth_client, edit_url):
        payload = "<script>alert(1)</script>"

        response = auth_client.post(
            edit_url, data=new_details(description=payload), follow_redirects=True
        )

        assert payload not in response.get_data(as_text=True)
        [row] = row_details(parse(response))
        assert row[1] == payload


# ------------------------------------------------------------------ #
# Neighbouring routes                                                 #
# ------------------------------------------------------------------ #


class TestNeighbouringRoutes:
    def test_add_form_still_opens_empty_with_todays_date(self, auth_client, app):
        first_day = date.today().isoformat()
        response = auth_client.get(path_for(app, "add_expense"))
        last_day = date.today().isoformat()

        assert response.status_code == 200
        page = parse(response)
        values = form_values(page)
        assert values.pop("date") in {first_day, last_day}
        assert values == {"amount": "", "category": "", "description": ""}
        assert any(b.text == "Add expense" for b in page.find_all("button"))

    def test_adding_an_expense_still_saves_a_new_row(
        self, auth_client, app, profile_url, expense_id
    ):
        before = all_expenses()

        response = auth_client.post(
            path_for(app, "add_expense"), data=new_details(), follow_redirects=True
        )

        assert response.request.path == profile_url
        assert len(success_elements(parse(response), "Expense added.")) == 1
        after = all_expenses()
        assert after[:-1] == before, "Existing expenses must not change"
        assert after[-1]["description"] == "Electricity"

    def test_delete_page_responds_and_deletes_nothing(
        self, auth_client, app, expense_id
    ):
        before = all_expenses()

        response = auth_client.get(path_for(app, "delete_expense", id=expense_id))

        assert response.status_code == 200
        assert all_expenses() == before

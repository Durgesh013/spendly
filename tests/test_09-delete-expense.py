"""Tests for Step 9, Delete Expense, written from .claude/specs/09-delete-expense.md.

The `app` fixture (conftest.py) gives each test a fresh seeded temporary
database, and `client` comes from pytest-flask.
"""

import importlib
import re
from contextlib import closing
from html.parser import HTMLParser

import pytest
from flask import url_for

from database import db

SUCCESS_MESSAGE = "Expense deleted."
PASSWORD = "password123"

# Ids that match no expense, including ones too large for SQLite to store.
MISSING_IDS = [0, 999999, 2**63 - 1, 2**63, 99999999999999999999]

# Values that are not expense ids at all.
INVALID_IDS = ["abc", "-1", "1.5", "1 OR 1=1", "9" * 5000]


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


def card(page, title):
    """Return the profile card whose heading is `title`."""
    for section in page.find_all("section"):
        if any(heading.text == title for heading in section.find_all("h2")):
            return section
    raise AssertionError(f"No card titled {title!r}")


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


def summary(page):
    return tuple(
        stat(page, label) for label in ("Total spent", "Transactions", "Top category")
    )


def category_rows(page):
    return [item.text for item in card(page, "By Category").find_all("li")]


def accessible_name(page, node):
    labelled_by = (node.attrs.get("aria-labelledby") or "").split()
    if labelled_by:
        return " ".join(page.find(id=ref).text for ref in labelled_by)
    return node.attrs.get("aria-label") or node.text or node.attrs.get("title") or ""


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


def confirm_form(page):
    """Return the form whose button is "Delete expense"."""
    forms = [
        form
        for form in page.find_all("form")
        if any(button.text == "Delete expense" for button in form.find_all("button"))
    ]
    assert len(forms) == 1, 'Expected one form with a "Delete expense" button'
    return forms[0]


def cancel_link(page):
    links = [a for a in page.find_all("a") if a.text == "Cancel"]
    assert len(links) == 1, 'Expected one "Cancel" link'
    return links[0]


def delete_link(cells):
    """Return the "Delete" link from a transaction row."""
    links = [a for a in cells[-1].find_all("a") if "Delete" in a.text]
    assert len(links) == 1, 'Expected one "Delete" link in the row'
    return links[0]


# ------------------------------------------------------------------ #
# App and database helpers                                            #
# ------------------------------------------------------------------ #


def path_for(app, endpoint, **values):
    with app.test_request_context():
        return url_for(endpoint, **values)


def delete_path(app, expense_id):
    return path_for(app, "delete_expense", id=expense_id)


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
    return db.create_expense(user_id, amount, category, expense_date, description)


def all_expenses():
    with closing(db.get_db()) as conn:
        return [dict(row) for row in conn.execute("SELECT * FROM expenses ORDER BY id")]


def all_expenses_except(expense_id):
    return [row for row in all_expenses() if row["id"] != expense_id]


def delete_user(user_id):
    with closing(db.get_db()) as conn, conn:
        conn.execute("DELETE FROM expenses WHERE user_id = ?", (user_id,))
        conn.execute("DELETE FROM users WHERE id = ?", (user_id,))


def assert_redirects_to_login(app, response):
    assert response.status_code == 302, "Expected a redirect to sign in"
    assert response.headers["Location"] == path_for(app, "login")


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
def delete_url(app, expense_id):
    return delete_path(app, expense_id)


@pytest.fixture
def profile_url(app):
    return path_for(app, "profile")


# ------------------------------------------------------------------ #
# Database layer                                                      #
# ------------------------------------------------------------------ #


class TestRemoveExpense:
    def test_remove_expense_own_row_returns_true_and_deletes_only_it(
        self, user_id, expense_id, other_expense_id
    ):
        make_expense(user_id, description="Sibling")
        expected = all_expenses_except(expense_id)

        assert db.remove_expense(expense_id, user_id) is True
        assert all_expenses() == expected

    @pytest.mark.parametrize("target", ["another_users", "missing"])
    def test_remove_expense_no_matching_row_returns_false_and_deletes_nothing(
        self, user_id, other_expense_id, target
    ):
        target_id = other_expense_id if target == "another_users" else 999999
        before = all_expenses()

        assert db.remove_expense(target_id, user_id) is False
        assert all_expenses() == before


# ------------------------------------------------------------------ #
# Access rules                                                        #
# ------------------------------------------------------------------ #


class TestSignedOutOrDeleted:
    @pytest.mark.parametrize("method", ["GET", "POST"])
    def test_signed_out_redirects_to_login_and_deletes_nothing(
        self, client, app, delete_url, method
    ):
        before = all_expenses()

        response = client.open(delete_url, method=method)

        assert_redirects_to_login(app, response)
        assert "Groceries" not in response.get_data(as_text=True)
        assert all_expenses() == before

    @pytest.mark.parametrize("method", ["GET", "POST"])
    @pytest.mark.parametrize("missing_id", [999999, 99999999999999999999])
    def test_signed_out_missing_id_redirects_to_login_rather_than_404(
        self, client, app, method, missing_id
    ):
        response = client.open(delete_path(app, missing_id), method=method)

        assert_redirects_to_login(app, response)

    @pytest.mark.parametrize("method", ["GET", "POST"])
    def test_after_logout_redirects_to_login_and_deletes_nothing(
        self, auth_client, app, delete_url, method
    ):
        auth_client.get(path_for(app, "logout"))
        before = all_expenses()

        response = auth_client.open(delete_url, method=method)

        assert_redirects_to_login(app, response)
        assert all_expenses() == before

    @pytest.mark.parametrize("method", ["GET", "POST"])
    def test_deleted_account_redirects_to_login_and_deletes_nothing(
        self, auth_client, app, user_id, other_expense_id, method
    ):
        delete_user(user_id)
        before = all_expenses()

        response = auth_client.open(delete_path(app, other_expense_id), method=method)

        assert_redirects_to_login(app, response)
        assert all_expenses() == before


class TestNotFound:
    @pytest.mark.parametrize("method", ["GET", "POST"])
    def test_another_users_expense_gives_same_404_as_missing_and_deletes_nothing(
        self, auth_client, app, other_expense_id, method
    ):
        before = all_expenses()

        not_owned = auth_client.open(delete_path(app, other_expense_id), method=method)
        missing = auth_client.open(delete_path(app, 999999), method=method)

        assert not_owned.status_code == missing.status_code == 404
        assert not_owned.data == missing.data, "Must not reveal which ids exist"
        assert "Private purchase" not in not_owned.get_data(as_text=True)
        assert all_expenses() == before

    @pytest.mark.parametrize("method", ["GET", "POST"])
    @pytest.mark.parametrize("missing_id", MISSING_IDS)
    def test_missing_or_oversized_id_gives_404_and_deletes_nothing(
        self, auth_client, app, expense_id, method, missing_id
    ):
        before = all_expenses()

        response = auth_client.open(delete_path(app, missing_id), method=method)

        assert response.status_code == 404
        assert all_expenses() == before

    @pytest.mark.parametrize("method", ["GET", "POST"])
    @pytest.mark.parametrize(
        "bad_id",
        INVALID_IDS,
        ids=["letters", "negative", "decimal", "sql", "5000_digits"],
    )
    def test_invalid_id_gives_404_and_deletes_nothing(
        self, auth_client, expense_id, method, bad_id
    ):
        before = all_expenses()

        response = auth_client.open(f"/expenses/{bad_id}/delete", method=method)

        assert response.status_code == 404
        assert all_expenses() == before

    def test_post_expense_gone_after_the_check_gives_404(
        self, auth_client, app, user_id, expense_id, delete_url, monkeypatch
    ):
        app_module = importlib.import_module(app.import_name)
        real_get_expense = app_module.get_expense
        checked = []

        def get_then_remove(*args, **kwargs):
            expense = real_get_expense(*args, **kwargs)
            with closing(db.get_db()) as conn, conn:
                conn.execute("DELETE FROM expenses WHERE id = ?", (expense_id,))
            checked.append(expense)
            return expense

        monkeypatch.setattr(app_module, "get_expense", get_then_remove)

        response = auth_client.post(delete_url)

        assert checked and checked[0] is not None, "get_expense() is called first"
        assert response.status_code == 404


# ------------------------------------------------------------------ #
# Confirmation page                                                   #
# ------------------------------------------------------------------ #


class TestConfirmationPage:
    @pytest.mark.parametrize(
        "amount, shown",
        [(1800.0, "₹1,800.00"), (0.01, "₹0.01"), (99999999.99, "₹99,999,999.99")],
    )
    def test_get_own_expense_shows_its_details(
        self, auth_client, app, user_id, amount, shown
    ):
        expense_id = make_expense(
            user_id,
            amount=amount,
            category="Entertainment",
            expense_date="2026-12-08",
            description="Cinema tickets",
        )

        response = auth_client.get(delete_path(app, expense_id))

        assert response.status_code == 200
        body = parse(response).find("body").text
        for detail in (shown, "Entertainment", "08 Dec 2026", "Cinema tickets"):
            assert detail in body, f"Confirmation page should show {detail!r}"

    def test_get_warns_and_offers_post_button_and_cancel_link(
        self, auth_client, delete_url, profile_url
    ):
        page = parse(auth_client.get(delete_url))

        body = page.find("body").text.lower()
        assert re.search(r"(cannot|can't|can’t) be undone", body), "Needs a warning"
        form = confirm_form(page)
        assert form.attrs.get("method", "").lower() == "post"
        assert form.attrs.get("action", "") in ("", delete_url)
        assert cancel_link(page).attrs.get("href") == profile_url

    @pytest.mark.parametrize("method", ["GET", "HEAD"])
    def test_opening_and_refreshing_deletes_nothing(
        self, auth_client, delete_url, method
    ):
        before = all_expenses()

        first = auth_client.open(delete_url, method=method)
        second = auth_client.open(delete_url, method=method)

        assert first.status_code == second.status_code == 200
        assert all_expenses() == before

    def test_following_cancel_shows_profile_and_deletes_nothing(
        self, auth_client, delete_url
    ):
        cancel = cancel_link(parse(auth_client.get(delete_url)))
        before = all_expenses()

        response = auth_client.get(cancel.attrs["href"])

        assert response.status_code == 200
        page = parse(response)
        assert [row[1] for row in row_details(page)] == ["Groceries"]
        assert not success_elements(page)
        assert all_expenses() == before

    def test_get_without_description_shows_a_dash_not_none(
        self, auth_client, app, user_id
    ):
        expense_id = make_expense(user_id, description=None)

        page = parse(auth_client.get(delete_path(app, expense_id)))

        body = page.find("body")
        assert any(node.text == "—" for node in body.walk()), "Expected a dash"
        assert "None" not in body.text

    def test_get_script_in_description_is_shown_as_plain_text(
        self, auth_client, app, user_id
    ):
        payload = "<script>alert(1)</script>"
        expense_id = make_expense(user_id, description=payload)

        response = auth_client.get(delete_path(app, expense_id))

        assert payload not in response.get_data(as_text=True)
        assert payload in parse(response).find("body").text

    def test_page_uses_shared_layout_own_stylesheet_and_no_inline_code(
        self, auth_client, app, delete_url
    ):
        response = auth_client.get(delete_url)
        page = parse(response)
        body = response.get_data(as_text=True)

        for name in ("css/style.css", "css/delete_expense.css"):
            href = path_for(app, "static", filename=name)
            assert page.find_all("link", href=href), f"Expected a link to {name}"
        assert "£" not in body and "$" not in body
        assert "confirm(" not in body
        assert not page.find_all("style"), "No <style> blocks"
        attributes = [name for node in page.walk() for name in node.attrs]
        assert "style" not in attributes, "No inline styles"
        assert not [name for name in attributes if name.startswith("on")]

    def test_page_stylesheet_has_no_hardcoded_hex_colours(self, client, app):
        url = path_for(app, "static", filename="css/delete_expense.css")

        with client.get(url) as response:
            assert response.status_code == 200
            css = re.sub(r"/\*.*?\*/", "", response.get_data(as_text=True), flags=re.S)

        assert not re.findall(r"#[0-9a-fA-F]{3,8}\b", css), "Use CSS variables"

    def test_links_follow_the_application_root(
        self, auth_client, app, expense_id, delete_url, profile_url
    ):
        root = {"SCRIPT_NAME": "/spendly"}

        confirm = parse(auth_client.get(delete_url, environ_overrides=root))
        listing = parse(auth_client.get(profile_url, environ_overrides=root))

        assert cancel_link(confirm).attrs["href"] == "/spendly" + profile_url
        [cells] = transaction_rows(listing)
        assert delete_link(cells).attrs["href"] == "/spendly" + delete_url


# ------------------------------------------------------------------ #
# Confirmed deletion                                                  #
# ------------------------------------------------------------------ #


class TestConfirmedDelete:
    def test_post_redirects_to_profile_and_deletes_only_that_expense(
        self,
        auth_client,
        user_id,
        expense_id,
        delete_url,
        profile_url,
        other_expense_id,
    ):
        make_expense(user_id)  # An identical duplicate, which must survive.
        expected = all_expenses_except(expense_id)

        response = auth_client.post(delete_url)

        assert response.status_code == 302
        assert response.headers["Location"] == profile_url
        assert all_expenses() == expected

    @pytest.mark.parametrize("where", ["form", "query_string"])
    def test_post_supplied_ids_are_ignored(
        self, auth_client, expense_id, delete_url, other_expense_id, where
    ):
        [other] = [r for r in all_expenses() if r["id"] == other_expense_id]
        extra = {"id": other_expense_id, "user_id": other["user_id"]}
        expected = all_expenses_except(expense_id)

        if where == "form":
            response = auth_client.post(delete_url, data=extra)
        else:
            response = auth_client.post(delete_url, query_string=extra)

        assert response.status_code == 302
        assert all_expenses() == expected

    def test_post_supplied_user_id_cannot_delete_another_users_expense(
        self, auth_client, app, other_expense_id
    ):
        [other] = [r for r in all_expenses() if r["id"] == other_expense_id]
        before = all_expenses()

        response = auth_client.post(
            delete_path(app, other_expense_id),
            data={"user_id": other["user_id"]},
            query_string={"user_id": other["user_id"]},
        )

        assert response.status_code == 404
        assert all_expenses() == before

    def test_success_message_shows_once_and_refresh_deletes_nothing_else(
        self, auth_client, user_id, delete_url, profile_url
    ):
        make_expense(user_id, description="Kept")

        response = auth_client.post(delete_url, follow_redirects=True)

        assert response.status_code == 200
        assert response.request.path == profile_url
        [message] = success_elements(parse(response))
        assert message.attrs.get("role") != "alert"
        assert not {"auth-error", "filter-error"} & set(message.classes)

        after = all_expenses()
        refreshed = parse(auth_client.get(profile_url))
        assert not success_elements(refreshed), "The message is shown only once"
        assert all_expenses() == after

    @pytest.mark.parametrize(
        "endpoint, method",
        [
            ("delete_expense", "POST"),
            ("delete_expense", "GET"),
            ("edit_expense", "GET"),
        ],
        ids=["confirm_again", "reopen_confirmation", "edit"],
    )
    def test_deleted_expense_gives_404_afterwards(
        self, auth_client, app, user_id, expense_id, delete_url, endpoint, method
    ):
        make_expense(user_id, description="Kept")
        auth_client.post(delete_url)
        before = all_expenses()

        response = auth_client.open(
            path_for(app, endpoint, id=expense_id), method=method
        )

        assert response.status_code == 404
        assert all_expenses() == before


# ------------------------------------------------------------------ #
# Profile page                                                        #
# ------------------------------------------------------------------ #


class TestProfilePage:
    def test_every_row_has_a_delete_link_after_edit_that_opens_its_confirmation(
        self, auth_client, app, user_id, profile_url
    ):
        newer = make_expense(
            user_id, amount=111.0, expense_date="2026-03-02", description="Lunch"
        )
        older = make_expense(
            user_id, amount=222.0, expense_date="2026-03-01", description=None
        )

        page = parse(auth_client.get(profile_url))

        rows = transaction_rows(page)
        assert len(rows) == 2
        names = []
        for cells, expense_id, amount in zip(
            rows, (newer, older), ("₹111.00", "₹222.00")
        ):
            links = cells[-1].find_all("a")
            assert [a.attrs.get("href") for a in links] == [
                path_for(app, "edit_expense", id=expense_id),
                delete_path(app, expense_id),
            ]
            link = delete_link(cells)
            assert link is links[1], '"Delete" comes after "Edit"'
            names.append(accessible_name(page, link))

            response = auth_client.get(link.attrs["href"])

            assert response.status_code == 200
            confirm = parse(response)
            assert confirm_form(confirm)
            assert amount in confirm.find("body").text

        assert all("Delete" in name and name != "Delete" for name in names), names
        assert len(set(names)) == 2, "Each link needs its own accessible name"

    def test_deleting_updates_list_totals_top_category_and_breakdown(
        self, auth_client, user_id, profile_url
    ):
        make_expense(user_id, 150.0, "Food", "2026-03-03", "Lunch")
        make_expense(user_id, 300.0, "Bills", "2026-03-02", "Water bill")
        make_expense(user_id, 50.0, "Transport", "2026-03-01", "Bus")
        page = parse(auth_client.get(profile_url))
        assert summary(page) == ("₹500.00", "3", "Bills")

        # Go through the links and form exactly as a user would.
        [cells] = [r for r in transaction_rows(page) if r[1].text == "Water bill"]
        url = delete_link(cells).attrs["href"]
        form = confirm_form(parse(auth_client.get(url)))
        response = auth_client.post(
            form.attrs.get("action") or url, follow_redirects=True
        )

        page = parse(response)
        assert row_details(page) == [
            ("03 Mar 2026", "Lunch", "Food", "₹150.00"),
            ("01 Mar 2026", "Bus", "Transport", "₹50.00"),
        ]
        assert summary(page) == ("₹200.00", "2", "Food")
        assert category_rows(page) == ["Food ₹150.00 75%", "Transport ₹50.00 25%"]

    def test_deleting_the_only_expense_shows_the_empty_profile(
        self, auth_client, app, user_id, profile_url
    ):
        # The same account's page before it had any expense is the reference.
        empty = parse(auth_client.get(profile_url))
        expense_id = make_expense(user_id)

        response = auth_client.post(delete_path(app, expense_id), follow_redirects=True)

        assert response.status_code == 200
        page = parse(response)
        assert transaction_rows(page) == []
        assert category_rows(page) == []
        assert summary(page) == summary(empty)
        for title in ("Recent Transactions", "By Category"):
            assert card(page, title).text == card(empty, title).text
            assert card(page, title).text != title, "Expected an empty message"

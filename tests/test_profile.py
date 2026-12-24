import re
from pathlib import Path

import pytest

from app import SAMPLE_PROFILE

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = ROOT / "templates" / "profile.html"
STYLESHEET = ROOT / "static" / "css" / "profile.css"
DEMO = {"email": "demo@spendly.com", "password": "demo123"}


@pytest.fixture
def page(client):
    """The profile page's HTML, as seen by the signed-in demo user."""
    client.post("/login", data=DEMO)
    response = client.get("/profile")
    assert response.status_code == 200
    return response.text


def test_signed_out_redirects_to_login(client):
    response = client.get("/profile")
    assert response.status_code == 302
    assert response.location == "/login"


def test_redirects_again_after_logout(client, page):
    client.get("/logout")
    assert client.get("/profile").location == "/login"


def test_stylesheet_is_linked_and_served(client, page):
    assert 'href="/static/css/profile.css"' in page
    assert client.get("/static/css/profile.css").status_code == 200


def test_user_card(page):
    # The navbar also shows the name, so match the page's own heading.
    assert '<h1 class="profile-name">Demo User</h1>' in page
    assert ">DU</div>" in page
    assert "demo@spendly.com" in page
    assert "Member since June 2026" in page


@pytest.mark.parametrize("label, value", [
    ("Total spent", "₹6,399.00"),
    ("Transactions", "8"),
    ("Top category", "Shopping"),
])
def test_stats(page, label, value):
    assert re.search(
        rf'<dt class="stat-label">{label}</dt>\s*'
        rf'<dd class="stat-value">{re.escape(value)}</dd>',
        page,
    )


def test_top_category_share(page):
    assert '<dd class="stat-note">34% of spending</dd>' in page


def test_transaction_table(page):
    body = page.split("<tbody>")[1].split("</tbody>")[0]
    rows = body.split("<tr>")[1:]
    transactions = SAMPLE_PROFILE["transactions"]
    assert len(rows) == len(transactions) == 8
    for row, transaction in zip(rows, transactions):
        category = transaction["category"]
        date = transaction["date"]
        assert f'{date:%d %b} <span class="ledger-year">{date.year}</span></time>' in row
        assert f">{transaction['description']}</td>" in row
        assert f'class="badge badge-{category.lower()}"><svg' in row
        assert f'<span class="ledger-label">{category}</span>' in row
        assert f">₹{transaction['amount']:,.2f}</td>" in row


def test_category_breakdown(page):
    rows = page.split('<li class="category-row">')[1:]
    categories = SAMPLE_PROFILE["categories"]
    percentages = [34, 28, 13, 10, 8, 5, 2]
    assert len(rows) == len(categories) == len(percentages)
    for row, category, percentage in zip(rows, categories, percentages):
        assert f">{category['name']}</span>" in row
        assert f">₹{category['total']:,.2f}</span>" in row
        assert f">{percentage}%</span>" in row
        assert f'value="{category["total"]}" max="6399.0"' in row


def test_navbar_shows_signed_in_user_not_sample_user(client):
    details = {"email": "asha@example.com", "password": "s3cret-pass"}
    client.post("/register", data={"name": "Asha Rao", **details})
    client.post("/login", data=details)
    page = client.get("/profile").text
    assert ">Asha Rao</a>" in page
    assert 'href="/logout"' in page


def test_sample_data_is_consistent():
    stats = SAMPLE_PROFILE["stats"]
    transactions = SAMPLE_PROFILE["transactions"]
    categories = SAMPLE_PROFILE["categories"]

    totals = {}
    for transaction in transactions:
        name = transaction["category"]
        totals[name] = totals.get(name, 0) + transaction["amount"]

    assert {c["name"]: c["total"] for c in categories} == totals
    assert stats["total_spent"] == sum(totals.values())
    assert stats["transaction_count"] == len(transactions)
    assert stats["top_category"] == categories[0]["name"]
    assert categories == sorted(categories, key=lambda c: -c["total"])
    dates = [transaction["date"] for transaction in transactions]
    assert dates == sorted(dates, reverse=True)


def test_every_category_has_a_badge_style():
    css = STYLESHEET.read_text(encoding="utf-8")
    for category in SAMPLE_PROFILE["categories"]:
        rule = rf"\.badge-{category['name'].lower()} {{ background: var\(.+\); color: var\(.+\); }}"
        assert re.search(rule, css)


@pytest.mark.parametrize("path", [TEMPLATE, STYLESHEET], ids=lambda p: p.name)
def test_no_hardcoded_hex_colours(path):
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", path.read_text(encoding="utf-8"))


def test_template_has_no_inline_styles():
    html = TEMPLATE.read_text(encoding="utf-8")
    assert "style=" not in html
    assert "<style" not in html

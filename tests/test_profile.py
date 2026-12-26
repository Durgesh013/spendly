"""The profile page's markup and styles, using the seeded demo user."""

import re
from datetime import date
from pathlib import Path

import pytest

from database.db import SAMPLE_EXPENSES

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


@pytest.mark.parametrize(
    "label, value",
    [
        ("Total spent", "₹6,399.00"),
        ("Transactions", "8"),
        ("Top category", "Shopping"),
    ],
)
def test_stats(page, label, value):
    assert re.search(
        rf'<dt class="stat-label">{label}</dt>\s*'
        rf'<dd class="stat-value">{re.escape(value)}</dd>',
        page,
    )


def test_transaction_table(page):
    body = page.split('<tbody role="rowgroup">')[1].split("</tbody>")[0]
    rows = body.split('<tr role="row">')[1:]
    assert len(rows) == len(SAMPLE_EXPENSES) == 8
    # Sample expenses are listed oldest first; the page shows newest first.
    for row, expense in zip(rows, reversed(SAMPLE_EXPENSES)):
        day, category, amount, description = expense
        assert f">{date.today().replace(day=day):%d %b %Y}</time>" in row
        assert f">{description}</td>" in row
        assert f'class="badge badge-{category.lower()}">{category}</span>' in row
        assert f">₹{amount:,.2f}</td>" in row


def test_category_breakdown(page):
    rows = page.split('<li class="category-row">')[1:]
    expected = [
        ("Shopping", 2200.0, 34),
        ("Bills", 1800.0, 28),
        ("Food", 830.0, 13),
        ("Health", 650.0, 10),
        ("Entertainment", 499.0, 8),
        ("Other", 300.0, 5),
        ("Transport", 120.0, 2),
    ]
    assert len(rows) == len(expected)
    for row, (name, amount, pct) in zip(rows, expected):
        assert f">{name}</span>" in row
        assert f">₹{amount:,.2f}</span>" in row
        assert f">{pct}%</span>" in row
        assert f'class="category-bar bar-{name.lower()}"' in row
        assert f'value="{amount}" max="2200.0"' in row


def test_navbar_shows_signed_in_user(page):
    assert ">Demo User</a>" in page
    assert 'href="/logout"' in page


def test_every_category_has_badge_and_bar_styles():
    css = STYLESHEET.read_text(encoding="utf-8")
    for name in {category.lower() for _, category, _, _ in SAMPLE_EXPENSES}:
        rule = rf"\.badge-{name} {{ background: var\(.+\); color: var\(.+\); }}"
        assert re.search(rule, css)
        assert f".bar-{name} {{ color: var(" in css


@pytest.mark.parametrize("path", [TEMPLATE, STYLESHEET], ids=lambda p: p.name)
def test_no_hardcoded_hex_colours(path):
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", path.read_text(encoding="utf-8"))


def test_template_has_no_inline_styles():
    html = TEMPLATE.read_text(encoding="utf-8")
    assert "style=" not in html
    assert "<style" not in html

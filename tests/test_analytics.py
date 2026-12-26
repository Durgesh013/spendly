import re

import pytest

ACTIVE_LINK = (
    r'<a href="/analytics" class="nav-page is-active" aria-current="page">Analytics</a>'
)
INACTIVE_LINK = r'<a href="/analytics" class="nav-page">Analytics</a>'


def sign_in(client):
    client.post("/login", data={"email": "demo@spendly.com", "password": "demo123"})


def test_signed_out_user_is_sent_to_login(client):
    response = client.get("/analytics")
    assert response.status_code == 302
    assert response.location == "/login"


def test_deleted_user_is_sent_to_login(client):
    with client.session_transaction() as client_session:
        client_session["user_id"] = 999999
    response = client.get("/analytics")
    assert response.status_code == 302
    assert response.location == "/login"


def test_signed_in_user_sees_coming_soon_page(client):
    sign_in(client)
    response = client.get("/analytics")
    assert response.status_code == 200
    assert "Advanced Analytics" in response.text
    assert "Coming soon" in response.text


def test_page_stylesheet_is_linked_and_served(client):
    sign_in(client)
    assert 'href="/static/css/analytics.css"' in client.get("/analytics").text
    assert client.get("/static/css/analytics.css").status_code == 200


def test_clock_icon_is_linked_and_served(client):
    sign_in(client)
    assert 'src="/static/img/analytics-clock.svg"' in client.get("/analytics").text
    assert client.get("/static/img/analytics-clock.svg").status_code == 200


def test_link_is_active_on_analytics_page(client):
    sign_in(client)
    assert re.search(ACTIVE_LINK, client.get("/analytics").text)


@pytest.mark.parametrize("path", ["/", "/profile", "/terms"])
def test_link_is_inactive_on_other_pages(client, path):
    sign_in(client)
    assert re.search(INACTIVE_LINK, client.get(path).text)


@pytest.mark.parametrize("path", ["/", "/login", "/register", "/terms"])
def test_link_is_hidden_when_signed_out(client, path):
    assert "/analytics" not in client.get(path).text

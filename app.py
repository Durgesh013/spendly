import os
import re
import secrets
import sqlite3
from datetime import date

from flask import Flask, redirect, render_template, request, session, url_for

from database.db import (
    authenticate_user,
    create_user,
    get_db,
    get_user_by_id,
    init_db,
    seed_db,
)

# Domain labels exclude dots so matching stays linear on hostile input.
EMAIL_PATTERN = re.compile(r"[^@\s]+@[^@\s.]+(?:\.[^@\s.]+)+")
MIN_PASSWORD_LENGTH = 8

# Static placeholder for Step 4; Step 5 replaces it with real data.
SAMPLE_PROFILE = {
    "user": {
        "name": "Demo User",
        "email": "demo@spendly.com",
        "member_since": date(2026, 6, 15),
    },
    "stats": {
        "total_spent": 6399.0,
        "transaction_count": 8,
        "top_category": "Shopping",
    },
    # Newest first.
    "transactions": [
        {
            "date": date(2026, 11, 27),
            "description": "Dinner out",
            "category": "Food",
            "amount": 380.0,
        },
        {
            "date": date(2026, 11, 23),
            "description": "Birthday gift",
            "category": "Other",
            "amount": 300.0,
        },
        {
            "date": date(2026, 11, 19),
            "description": "New shoes",
            "category": "Shopping",
            "amount": 2200.0,
        },
        {
            "date": date(2026, 11, 15),
            "description": "Movie night",
            "category": "Entertainment",
            "amount": 499.0,
        },
        {
            "date": date(2026, 11, 12),
            "description": "Pharmacy",
            "category": "Health",
            "amount": 650.0,
        },
        {
            "date": date(2026, 11, 8),
            "description": "Electricity bill",
            "category": "Bills",
            "amount": 1800.0,
        },
        {
            "date": date(2026, 11, 5),
            "description": "Metro card recharge",
            "category": "Transport",
            "amount": 120.0,
        },
        {
            "date": date(2026, 11, 2),
            "description": "Groceries",
            "category": "Food",
            "amount": 450.0,
        },
    ],
    # Largest total first.
    "categories": [
        {"name": "Shopping", "total": 2200.0},
        {"name": "Bills", "total": 1800.0},
        {"name": "Food", "total": 830.0},
        {"name": "Health", "total": 650.0},
        {"name": "Entertainment", "total": 499.0},
        {"name": "Other", "total": 300.0},
        {"name": "Transport", "total": 120.0},
    ],
}

app = Flask(__name__)
# Without SECRET_KEY set, every restart signs all users out.
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex()
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

with app.app_context():
    init_db()
    seed_db()


def _registration_error(name, email, password):
    """Return the first validation error message, or None if all is valid."""
    if not name:
        return "Please enter your full name."
    if not EMAIL_PATTERN.fullmatch(email):
        return "Please enter a valid email address."
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters."
    return None


def _current_user():
    """Return the signed-in user, or None if signed out or since deleted."""
    user_id = session.get("user_id")
    return None if user_id is None else get_user_by_id(user_id)


@app.context_processor
def inject_current_user():
    """Make current_user available in every template."""
    return {"current_user": _current_user()}


@app.after_request
def prevent_auth_page_caching(response):
    """Stop the Back button showing a saved sign-in form to a signed-in user."""
    if request.endpoint in ("login", "register"):
        response.headers["Cache-Control"] = "no-store"
    return response


# ------------------------------------------------------------------ #
# Routes                                                              #
# ------------------------------------------------------------------ #

@app.route("/")
def landing():
    return render_template("landing.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if _current_user():
        return redirect(url_for("landing"))

    if request.method == "GET":
        return render_template("register.html")

    name = request.form.get("name", "").strip()
    email = request.form.get("email", "").strip().lower()
    password = request.form.get("password", "")

    error = _registration_error(name, email, password)
    if error:
        return render_template(
            "register.html", error=error, name=name, email=email
        ), 400

    try:
        create_user(name, email, password)
    except sqlite3.IntegrityError:
        error = "This email is already registered. Please sign in instead."
        return render_template(
            "register.html", error=error, name=name, email=email
        ), 409

    return redirect(url_for("login", registered=1))


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method != "POST":
        if _current_user():
            return redirect(url_for("landing"))
        registered = "registered" in request.args
        return render_template("login.html", registered=registered)

    email = request.form.get("email", "").strip().lower()
    password = request.form.get("password", "")

    if not email or not password:
        error = "Please enter your email and password."
        return render_template("login.html", error=error, email=email), 400

    user_id = authenticate_user(email, password)
    if user_id is None:
        error = "Invalid email or password."
        return render_template("login.html", error=error, email=email), 401

    session.clear()
    session["user_id"] = user_id
    return redirect(url_for("landing"))


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("landing"))


@app.route("/profile")
def profile():
    if not session.get("user_id"):
        return redirect(url_for("login"))
    return render_template("profile.html", **SAMPLE_PROFILE)


@app.route("/terms")
def terms():
    return render_template("terms.html")


@app.route("/privacy")
def privacy():
    return render_template("privacy.html")


# ------------------------------------------------------------------ #
# Placeholder routes — students will implement these                  #
# ------------------------------------------------------------------ #

@app.route("/expenses/add")
def add_expense():
    return "Add expense — coming in Step 7"


@app.route("/expenses/<int:id>/edit")
def edit_expense(id):
    return "Edit expense — coming in Step 8"


@app.route("/expenses/<int:id>/delete")
def delete_expense(id):
    return "Delete expense — coming in Step 9"


if __name__ == "__main__":
    app.run(debug=True, port=5001)

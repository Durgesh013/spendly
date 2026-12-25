import os
import re
import secrets
import sqlite3

from flask import Flask, redirect, render_template, request, session, url_for

from database import queries
from database.db import (
    authenticate_user,
    create_user,
    get_user_by_id,
    init_db,
    seed_db,
)

# Domain labels exclude dots so matching stays linear on hostile input.
EMAIL_PATTERN = re.compile(r"[^@\s]+@[^@\s.]+(?:\.[^@\s.]+)+")
MIN_PASSWORD_LENGTH = 8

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
    user_id = session.get("user_id")
    # None if signed out, or if the account has since been deleted.
    user = queries.get_user_by_id(user_id)
    if user is None:
        return redirect(url_for("login"))

    # Transaction history
    transactions = queries.get_recent_transactions(user_id)

    # Summary stats
    stats = queries.get_summary_stats(user_id)

    # Category breakdown
    categories = queries.get_category_breakdown(user_id)

    return render_template(
        "profile.html",
        user=user,
        stats=stats,
        transactions=transactions,
        categories=categories,
    )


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

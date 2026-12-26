import os
import re
import secrets
import sqlite3
from calendar import monthrange
from datetime import date, datetime

from flask import (
    Flask,
    abort,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.routing import IntegerConverter

from database import queries
from database.db import (
    CATEGORIES,
    authenticate_user,
    create_expense,
    create_user,
    get_expense,
    get_user_by_id,
    init_db,
    remove_expense,
    seed_db,
    update_expense,
)

# Domain labels exclude dots so matching stays linear on hostile input.
EMAIL_PATTERN = re.compile(r"[^@\s]+@[^@\s.]+(?:\.[^@\s.]+)+")
MIN_PASSWORD_LENGTH = 8
# ASCII digits only. The lookahead needs a non-zero digit, ruling out 0 and 0.00.
AMOUNT_PATTERN = re.compile(r"(?=.*[1-9])[0-9]{0,8}(?:\.[0-9]{1,2})?")
MAX_DESCRIPTION_LENGTH = 200

app = Flask(__name__)
# Without SECRET_KEY set, every restart signs all users out.
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex()
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"


class ExpenseIdConverter(IntegerConverter):
    """An integer short enough for int(), which rejects over 4300 digits."""

    regex = r"[0-9]{1,100}"


app.url_map.converters["expense_id"] = ExpenseIdConverter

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


def _parse_date(value):
    """Return value as a "YYYY-MM-DD" string, or None if it is not a valid date."""
    try:
        # strptime accepts "2026-1-5", which must be padded to compare as text.
        return datetime.strptime(value, "%Y-%m-%d").date().isoformat()
    except ValueError:
        return None


def _expense_error(amount, category, expense_date, description):
    """Return the first validation error message, or None if all is valid."""
    if not AMOUNT_PATTERN.fullmatch(amount):
        return (
            "Please enter an amount between ₹0.01 and ₹99,999,999.99, "
            "with up to 2 decimal places."
        )
    if category not in CATEGORIES:
        return "Please choose a category."
    if _parse_date(expense_date) is None:
        return "Please enter a valid date."
    if len(description) > MAX_DESCRIPTION_LENGTH:
        return f"Description must be {MAX_DESCRIPTION_LENGTH} characters or fewer."
    return None


def _submitted_expense():
    """Return the submitted expense form fields as text, not yet validated."""
    return {
        "amount": request.form.get("amount", "").strip(),
        # Not trimmed: it must match a category exactly.
        "category": request.form.get("category", ""),
        "date": request.form.get("date", "").strip(),
        "description": request.form.get("description", "").strip(),
    }


def _expense_values(form):
    """Return a validated form as (amount, category, date, description)."""
    return (
        float(form["amount"]),
        form["category"],
        _parse_date(form["date"]),
        form["description"] or None,
    )


def _requested_date_range():
    """Return the requested (date_from, date_to), or (None, None) for all time.

    Flashes an error if the dates are the wrong way round.
    """
    date_from = _parse_date(request.args.get("date_from", ""))
    date_to = _parse_date(request.args.get("date_to", ""))
    if date_from is None or date_to is None:
        return None, None
    if date_from > date_to:
        flash("Start date must be before end date.", "date_filter")
        return None, None
    return date_from, date_to


def _months_before(day, months):
    """Return the same day some months earlier, or that month's last day if shorter."""
    year, month_index = divmod(day.year * 12 + day.month - 1 - months, 12)
    month = month_index + 1
    last_day = monthrange(year, month)[1]
    return date(year, month, min(day.day, last_day))


def _date_presets(today, date_from, date_to):
    """Return the quick-select ranges, marking the one that is currently applied."""
    month_start = today.replace(day=1)
    month_end = today.replace(day=monthrange(today.year, today.month)[1])
    ranges = [
        ("This Month", month_start.isoformat(), month_end.isoformat()),
        ("Last 3 Months", _months_before(today, 3).isoformat(), today.isoformat()),
        ("Last 6 Months", _months_before(today, 6).isoformat(), today.isoformat()),
        ("All Time", None, None),
    ]
    return [
        {
            "label": label,
            "date_from": start,
            "date_to": end,
            "active": (start, end) == (date_from, date_to),
        }
        for label, start, end in ranges
    ]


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
        return (
            render_template("register.html", error=error, name=name, email=email),
            400,
        )

    try:
        create_user(name, email, password)
    except sqlite3.IntegrityError:
        error = "This email is already registered. Please sign in instead."
        return (
            render_template("register.html", error=error, name=name, email=email),
            409,
        )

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

    # Date filter
    date_from, date_to = _requested_date_range()
    presets = _date_presets(date.today(), date_from, date_to)

    # Transaction history
    transactions = queries.get_recent_transactions(
        user_id, date_from=date_from, date_to=date_to
    )

    # Summary stats
    stats = queries.get_summary_stats(user_id, date_from, date_to)

    # Category breakdown
    categories = queries.get_category_breakdown(user_id, date_from, date_to)

    return render_template(
        "profile.html",
        user=user,
        stats=stats,
        transactions=transactions,
        categories=categories,
        date_from=date_from,
        date_to=date_to,
        presets=presets,
        is_custom_range=not any(preset["active"] for preset in presets),
    )


@app.route("/expenses/add", methods=["GET", "POST"])
def add_expense():
    user = _current_user()
    if user is None:
        return redirect(url_for("login"))

    if request.method != "POST":
        form = {"date": date.today().isoformat()}
        return render_template("add_expense.html", form=form, categories=CATEGORIES)

    form = _submitted_expense()
    error = _expense_error(
        form["amount"], form["category"], form["date"], form["description"]
    )
    if error:
        return (
            render_template(
                "add_expense.html", error=error, form=form, categories=CATEGORIES
            ),
            400,
        )

    create_expense(user["id"], *_expense_values(form))
    flash("Expense added.", "success")
    return redirect(url_for("profile"))


@app.route("/expenses/<expense_id:id>/edit", methods=["GET", "POST"])
def edit_expense(id):
    user = _current_user()
    if user is None:
        return redirect(url_for("login"))

    # None if it does not exist or belongs to someone else.
    expense = get_expense(id, user["id"])
    if expense is None:
        abort(404)

    if request.method != "POST":
        form = {
            "amount": f"{expense['amount']:.2f}",
            "category": expense["category"],
            "date": expense["date"],
            "description": expense["description"] or "",
        }
        return render_template(
            "edit_expense.html", expense_id=id, form=form, categories=CATEGORIES
        )

    form = _submitted_expense()
    error = _expense_error(
        form["amount"], form["category"], form["date"], form["description"]
    )
    if error:
        return (
            render_template(
                "edit_expense.html",
                error=error,
                expense_id=id,
                form=form,
                categories=CATEGORIES,
            ),
            400,
        )

    updated = update_expense(id, user["id"], *_expense_values(form))
    if not updated:
        # Deleted since it was checked above.
        abort(404)
    flash("Expense updated.", "success")
    return redirect(url_for("profile"))


@app.route("/expenses/<expense_id:id>/delete", methods=["GET", "POST"])
def delete_expense(id):
    user = _current_user()
    if user is None:
        return redirect(url_for("login"))

    # None if it does not exist or belongs to someone else.
    expense = get_expense(id, user["id"])
    if expense is None:
        abort(404)

    # Only a POST may delete: browsers and link previews can follow links.
    if request.method != "POST":
        return render_template(
            "delete_expense.html",
            expense=expense,
            expense_date=date.fromisoformat(expense["date"]),
        )

    removed = remove_expense(id, user["id"])
    if not removed:
        # Deleted since it was checked above.
        abort(404)
    flash("Expense deleted.", "success")
    return redirect(url_for("profile"))


@app.route("/analytics")
def analytics():
    if _current_user() is None:
        return redirect(url_for("login"))
    return render_template("analytics.html")


@app.route("/terms")
def terms():
    return render_template("terms.html")


@app.route("/privacy")
def privacy():
    return render_template("privacy.html")


if __name__ == "__main__":
    app.run(debug=True, port=5001)

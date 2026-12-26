"""Read-only queries behind the profile page.

The expense queries take an optional date range: date_from and date_to are
inclusive "YYYY-MM-DD" strings, and apply only when both are given.
"""

from contextlib import closing
from datetime import date

from database.db import get_db


def _date_filter(date_from, date_to):
    """Return an SQL condition for the range, and its parameters.

    The SQL is always a fixed string: dates are only ever passed as parameters.
    """
    if date_from and date_to:
        return " AND date BETWEEN ? AND ? ", (date_from, date_to)
    return "", ()


# ------------------------------------------------------------------ #
# User                                                                #
# ------------------------------------------------------------------ #


def get_user_by_id(user_id):
    """Return the user's name, email and member_since, or None if not found.

    member_since looks like "January 2026", or is None if the account has no
    creation date.
    """
    with closing(get_db()) as conn:
        row = conn.execute(
            "SELECT name, email, created_at FROM users WHERE id = ?", (user_id,)
        ).fetchone()

    if row is None:
        return None

    member_since = None
    if row["created_at"]:
        # created_at is "YYYY-MM-DD HH:MM:SS"; only the date is needed.
        member_since = date.fromisoformat(row["created_at"][:10]).strftime("%B %Y")
    return {"name": row["name"], "email": row["email"], "member_since": member_since}


# ------------------------------------------------------------------ #
# Transaction history                                                 #
# ------------------------------------------------------------------ #


def get_recent_transactions(user_id, limit=10, date_from=None, date_to=None):
    """Return the user's latest expenses as a list of dicts, newest first.

    Each has id, date (a datetime.date), description (may be None), category
    and amount.
    """
    condition, bounds = _date_filter(date_from, date_to)
    with closing(get_db()) as conn:
        rows = conn.execute(
            "SELECT id, date, description, category, amount FROM expenses "
            "WHERE user_id = ?" + condition + " ORDER BY date DESC, id DESC LIMIT ?",
            (user_id, *bounds, limit),
        ).fetchall()

    return [
        {
            "id": row["id"],
            "date": date.fromisoformat(row["date"]),
            "description": row["description"],
            "category": row["category"],
            "amount": row["amount"],
        }
        for row in rows
    ]


# ------------------------------------------------------------------ #
# Summary stats                                                       #
# ------------------------------------------------------------------ #


def get_summary_stats(user_id, date_from=None, date_to=None):
    """Return total_spent, transaction_count and top_category for the user.

    top_category is the category with the largest total (ties go to the first
    by name), or "—" if there are no expenses.
    """
    condition, bounds = _date_filter(date_from, date_to)
    with closing(get_db()) as conn:
        row = conn.execute(
            """
            SELECT
                COALESCE(SUM(amount), 0) AS total_spent,
                COUNT(*) AS transaction_count,
                (
                    SELECT category
                    FROM expenses
                    WHERE user_id = ?"""
            + condition
            + """
                    GROUP BY category
                    ORDER BY SUM(amount) DESC, category
                    LIMIT 1
                ) AS top_category
            FROM expenses
            WHERE user_id = ?"""
            + condition,
            (user_id, *bounds, user_id, *bounds),
        ).fetchone()

    return {
        "total_spent": row["total_spent"],
        "transaction_count": row["transaction_count"],
        "top_category": row["top_category"] or "—",
    }


# ------------------------------------------------------------------ #
# Category breakdown                                                  #
# ------------------------------------------------------------------ #


def get_category_breakdown(user_id, date_from=None, date_to=None):
    """Return the user's spending per category, largest first.

    Each item has name, amount and pct, an integer share of total spending.
    The pct values sum to 100, or are all 0 if the total is zero.
    """
    condition, bounds = _date_filter(date_from, date_to)
    with closing(get_db()) as conn:
        rows = conn.execute(
            "SELECT category, SUM(amount) AS total FROM expenses "
            "WHERE user_id = ?" + condition + " GROUP BY category "
            "ORDER BY total DESC, category ASC",
            (user_id, *bounds),
        ).fetchall()

    grand_total = sum(row["total"] for row in rows)
    categories = [
        {
            "name": row["category"],
            "amount": row["total"],
            "pct": round(row["total"] / grand_total * 100) if grand_total else 0,
        }
        for row in rows
    ]
    if grand_total:
        # The largest category absorbs the rounding remainder.
        categories[0]["pct"] += 100 - sum(item["pct"] for item in categories)
    return categories

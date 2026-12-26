import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path

from werkzeug.security import check_password_hash, generate_password_hash

DB_PATH = Path(__file__).resolve().parent.parent / "expense_tracker.db"

# Checked when an email is unknown, so login takes as long as for a real user.
DUMMY_PASSWORD_HASH = generate_password_hash("dummy")

# Each needs matching badge and bar colours in profile.css.
CATEGORIES = (
    "Food",
    "Transport",
    "Bills",
    "Health",
    "Entertainment",
    "Shopping",
    "Other",
)

# (day of month, category, amount, description)
# Days stay <= 28 so they are valid in every month.
SAMPLE_EXPENSES = [
    (2, "Food", 450.0, "Groceries"),
    (5, "Transport", 120.0, "Metro card recharge"),
    (8, "Bills", 1800.0, "Electricity bill"),
    (12, "Health", 650.0, "Pharmacy"),
    (15, "Entertainment", 499.0, "Movie night"),
    (19, "Shopping", 2200.0, "New shoes"),
    (23, "Other", 300.0, "Birthday gift"),
    (27, "Food", 380.0, "Dinner out"),
]


def get_db():
    """Return a SQLite connection. The caller is responsible for closing it."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    """Create all tables if they do not already exist."""
    with closing(get_db()) as conn, conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                created_at TEXT DEFAULT (datetime('now'))
            )
            """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS expenses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                amount REAL NOT NULL,
                category TEXT NOT NULL,
                date TEXT NOT NULL,
                description TEXT,
                created_at TEXT DEFAULT (datetime('now')),
                FOREIGN KEY (user_id) REFERENCES users (id)
            )
            """)


def seed_db():
    """Insert a demo user and sample expenses, unless any user exists."""
    with closing(get_db()) as conn, conn:
        # Lock before checking so concurrent startups cannot both seed.
        conn.execute("BEGIN IMMEDIATE")
        if conn.execute("SELECT 1 FROM users LIMIT 1").fetchone():
            return

        user_id = conn.execute(
            "INSERT INTO users (name, email, password_hash) VALUES (?, ?, ?)",
            ("Demo User", "demo@spendly.com", generate_password_hash("demo123")),
        ).lastrowid

        today = date.today()
        conn.executemany(
            "INSERT INTO expenses (user_id, amount, category, date, description) "
            "VALUES (?, ?, ?, ?, ?)",
            [
                (
                    user_id,
                    amount,
                    category,
                    today.replace(day=day).isoformat(),
                    description,
                )
                for day, category, amount, description in SAMPLE_EXPENSES
            ],
        )


def create_user(name, email, password):
    """Insert a user with a hashed password and return the new id.

    Pass an already trimmed, lowercased email: the UNIQUE constraint is
    case-sensitive. Raises sqlite3.IntegrityError if the email is taken.
    """
    with closing(get_db()) as conn, conn:
        return conn.execute(
            "INSERT INTO users (name, email, password_hash) VALUES (?, ?, ?)",
            (name, email, generate_password_hash(password)),
        ).lastrowid


def authenticate_user(email, password):
    """Return the user's id if the credentials are correct, otherwise None.

    Pass an already trimmed, lowercased email, as for create_user().
    """
    with closing(get_db()) as conn:
        user = conn.execute(
            "SELECT id, password_hash FROM users WHERE email = ?", (email,)
        ).fetchone()

    password_hash = user["password_hash"] if user else DUMMY_PASSWORD_HASH
    password_matches = check_password_hash(password_hash, password)
    return user["id"] if user and password_matches else None


def get_user_by_id(user_id):
    """Return the user's id, name and email, or None if there is no such user."""
    with closing(get_db()) as conn:
        return conn.execute(
            "SELECT id, name, email FROM users WHERE id = ?", (user_id,)
        ).fetchone()


def create_expense(user_id, amount, category, expense_date, description):
    """Insert an expense and return the new id.

    Pass already validated values: expense_date as "YYYY-MM-DD", and
    description as None if there is none.
    """
    with closing(get_db()) as conn, conn:
        return conn.execute(
            "INSERT INTO expenses (user_id, amount, category, date, description) "
            "VALUES (?, ?, ?, ?, ?)",
            (user_id, amount, category, expense_date, description),
        ).lastrowid


def get_expense(expense_id, user_id):
    """Return the user's expense, or None if they have no expense with that id.

    Has id, amount, category, date ("YYYY-MM-DD") and description (may be None).
    """
    with closing(get_db()) as conn:
        try:
            return conn.execute(
                "SELECT id, amount, category, date, description FROM expenses "
                "WHERE id = ? AND user_id = ?",
                (expense_id, user_id),
            ).fetchone()
        except OverflowError:
            # The id is too large for SQLite to store, so it cannot exist.
            return None


def update_expense(expense_id, user_id, amount, category, expense_date, description):
    """Update the user's expense. Return False if they have none with that id.

    Pass already validated values, as for create_expense().
    """
    with closing(get_db()) as conn, conn:
        cursor = conn.execute(
            "UPDATE expenses SET amount = ?, category = ?, date = ?, description = ? "
            "WHERE id = ? AND user_id = ?",
            (amount, category, expense_date, description, expense_id, user_id),
        )
        return cursor.rowcount == 1


def remove_expense(expense_id, user_id):
    """Delete the user's expense. Return False if they have none with that id."""
    with closing(get_db()) as conn, conn:
        cursor = conn.execute(
            "DELETE FROM expenses WHERE id = ? AND user_id = ?", (expense_id, user_id)
        )
        return cursor.rowcount == 1

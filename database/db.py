import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path

from werkzeug.security import generate_password_hash

DB_PATH = Path(__file__).resolve().parent.parent / "expense_tracker.db"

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
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                created_at TEXT DEFAULT (datetime('now'))
            )
            """
        )
        conn.execute(
            """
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
            """
        )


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
                (user_id, amount, category, today.replace(day=day).isoformat(), description)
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

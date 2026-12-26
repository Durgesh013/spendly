"""Shared fixtures. Keeps every test away from the real database.

Importing app runs init_db() and seed_db(), so DB_PATH is redirected here,
before pytest collects any test module that could import it.
"""

import tempfile
from pathlib import Path

import pytest

from database import db

REAL_DB_PATH = db.DB_PATH
_import_dir = tempfile.TemporaryDirectory()
db.DB_PATH = Path(_import_dir.name) / "import.db"


@pytest.fixture
def app(tmp_path, monkeypatch):
    """The Flask app, backed by a fresh seeded database for each test."""
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "test.db")
    assert db.DB_PATH != REAL_DB_PATH

    from app import app as flask_app

    # app is cached after its first import, so set up this test's database here.
    db.init_db()
    db.seed_db()
    monkeypatch.setitem(flask_app.config, "TESTING", True)
    return flask_app

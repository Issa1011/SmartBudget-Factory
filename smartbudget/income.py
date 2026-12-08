"""Validate income and store them in a local SQLite database."""

from contextlib import closing
import sqlite3

from smartbudget.expenses import DATABASE_PATH
from smartbudget.validation import validate_registration


def initialize_database(database_path=DATABASE_PATH):
    with closing(sqlite3.connect(database_path)) as connection:
        with connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS income (
                    id INTEGER PRIMARY KEY,
                    amount TEXT NOT NULL,
                    date TEXT NOT NULL,
                    category TEXT NOT NULL
                )
            """)


def register_income(amount, income_date, category, database_path=DATABASE_PATH):
    """Validate all fields before inserting; raise ValueError for invalid input."""
    fields = validate_registration(amount, income_date, category)

    with closing(sqlite3.connect(database_path)) as connection:
        with connection:
            # Decimal text preserves the entered value without float rounding.
            connection.execute(
                "INSERT INTO income (amount, date, category) VALUES (?, ?, ?)",
                fields,
            )


def list_income(database_path=DATABASE_PATH):
    with closing(sqlite3.connect(database_path)) as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute(
            "SELECT amount, date, category FROM income ORDER BY id"
        ).fetchall()
    return [dict(row) for row in rows]

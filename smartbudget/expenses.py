"""Validate expenses and store them in a local SQLite database."""

from contextlib import closing
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
import sqlite3


DATABASE_PATH = Path(__file__).with_name("db.sqlite3")


def initialize_database(database_path=DATABASE_PATH):
    with closing(sqlite3.connect(database_path)) as connection:
        with connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS expenses (
                    id INTEGER PRIMARY KEY,
                    amount TEXT NOT NULL,
                    date TEXT NOT NULL,
                    category TEXT NOT NULL
                )
            """)


def register_expense(amount, expense_date, category, database_path=DATABASE_PATH):
    """Validate all fields before inserting; raise ValueError for invalid input."""
    try:
        number = Decimal(str(amount).strip())
    except InvalidOperation:
        raise ValueError("Amount must be a positive number.") from None
    if not number.is_finite() or number <= 0:
        raise ValueError("Amount must be a positive number.")

    try:
        valid_date = date.fromisoformat(str(expense_date))
    except ValueError:
        raise ValueError("Date must be a valid date (YYYY-MM-DD).") from None

    if not isinstance(category, str) or not category.strip():
        raise ValueError("Category must not be empty.")

    with closing(sqlite3.connect(database_path)) as connection:
        with connection:
            # Decimal text preserves the entered value without float rounding.
            connection.execute(
                "INSERT INTO expenses (amount, date, category) VALUES (?, ?, ?)",
                (str(number), valid_date.isoformat(), category.strip()),
            )


def list_expenses(database_path=DATABASE_PATH):
    with closing(sqlite3.connect(database_path)) as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute(
            "SELECT amount, date, category FROM expenses ORDER BY id"
        ).fetchall()
    return [dict(row) for row in rows]

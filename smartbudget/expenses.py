"""Validate expenses and store them in a local SQLite database."""

from contextlib import closing
from decimal import Decimal
from pathlib import Path
import sqlite3

from smartbudget.validation import validate_registration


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
            connection.execute(
                "CREATE INDEX IF NOT EXISTS expenses_date ON expenses (date)"
            )
            connection.execute("""
                CREATE TABLE IF NOT EXISTS monthly_budgets (
                    month TEXT PRIMARY KEY NOT NULL,
                    amount TEXT NOT NULL
                )
            """)
            connection.execute("""
                CREATE TABLE IF NOT EXISTS savings_goal (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    target TEXT NOT NULL,
                    saved TEXT NOT NULL
                )
            """)


def register_expense(amount, expense_date, category, database_path=DATABASE_PATH):
    """Validate all fields before inserting; raise ValueError for invalid input."""
    fields = validate_registration(amount, expense_date, category)

    with closing(sqlite3.connect(database_path)) as connection:
        with connection:
            # Decimal text preserves the entered value without float rounding.
            connection.execute(
                "INSERT INTO expenses (amount, date, category) VALUES (?, ?, ?)",
                fields,
            )


def list_expenses(database_path=DATABASE_PATH):
    with closing(sqlite3.connect(database_path)) as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute(
            "SELECT amount, date, category FROM expenses ORDER BY id"
        ).fetchall()
    rows.sort(key=lambda row: Decimal(row["amount"]), reverse=True)
    return [dict(row) for row in rows]

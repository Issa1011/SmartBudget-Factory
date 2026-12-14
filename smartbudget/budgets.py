"""Store monthly spending limits and compare them with recorded expenses."""

from calendar import monthrange
from contextlib import closing
from decimal import Decimal
import sqlite3

from smartbudget.expenses import DATABASE_PATH
from smartbudget.validation import validate_amount


def save_budget(month_start, amount, database_path=DATABASE_PATH):
    amount = validate_amount(amount)
    month = month_start.replace(day=1).isoformat()
    with closing(sqlite3.connect(database_path)) as connection, connection:
        connection.execute(
            """
            INSERT INTO monthly_budgets (month, amount) VALUES (?, ?)
            ON CONFLICT(month) DO UPDATE SET amount = excluded.amount
            """,
            (month, str(amount)),
        )


def monthly_totals(month_start, database_path=DATABASE_PATH):
    month = month_start.replace(day=1).isoformat()
    _, last_day = monthrange(month_start.year, month_start.month)
    month_end = month_start.replace(day=last_day).isoformat()
    with closing(sqlite3.connect(database_path)) as connection:
        connection.execute("BEGIN")
        budget = connection.execute(
            "SELECT amount FROM monthly_budgets WHERE month = ?", (month,)
        ).fetchone()
        expenses = connection.execute(
            "SELECT amount FROM expenses WHERE date BETWEEN ? AND ?",
            (month, month_end),
        )
        spent = sum((Decimal(amount) for (amount,) in expenses), Decimal(0))
    return Decimal(budget[0]) if budget else None, spent

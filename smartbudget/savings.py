"""Store the current savings goal in the SmartBudget database."""

from contextlib import closing
from decimal import Decimal
import re
import sqlite3

from smartbudget.expenses import DATABASE_PATH


def _amount(value, label):
    text = str(value).strip()
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]*)?|\.[0-9]+", text):
        raise ValueError(f"{label} must be a non-negative decimal number.")
    return Decimal(text)


def save_goal(target, saved, database_path=DATABASE_PATH):
    target = _amount(target, "Target amount")
    if target == 0:
        raise ValueError("Target amount must be greater than zero.")
    saved = _amount(saved, "Current saved amount")
    with closing(sqlite3.connect(database_path)) as connection, connection:
        connection.execute(
            """
            INSERT INTO savings_goal (id, target, saved) VALUES (1, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                target = excluded.target, saved = excluded.saved
            """,
            (str(target), str(saved)),
        )


def load_goal(database_path=DATABASE_PATH):
    with closing(sqlite3.connect(database_path)) as connection:
        row = connection.execute(
            "SELECT target, saved FROM savings_goal WHERE id = 1"
        ).fetchone()
    return (Decimal(row[0]), Decimal(row[1])) if row else None

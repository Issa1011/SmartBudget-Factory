from datetime import date
import sqlite3

import pytest

from smartbudget.expenses import initialize_database, list_expenses, register_expense


@pytest.fixture
def database(tmp_path):
    path = tmp_path / "expenses.sqlite3"
    initialize_database(path)
    return path


def test_register_and_reload_multiple_expenses(database):
    assert list_expenses(database) == []
    register_expense("12.50", date(2026, 12, 4), " Food ", database)
    register_expense("0.1234567890123456789", "2024-02-29", "Transport", database)
    register_expense("9", "2026-12-05", "Books", database)
    register_expense("12.5", "2026-12-01", "Rent", database)
    register_expense("100", "2026-12-02", "Travel", database)
    initialize_database(database)
    assert list_expenses(database) == [
        {"amount": "100", "date": "2026-12-02", "category": "Travel"},
        {"amount": "12.50", "date": "2026-12-04", "category": "Food"},
        {"amount": "12.5", "date": "2026-12-01", "category": "Rent"},
        {"amount": "9", "date": "2026-12-05", "category": "Books"},
        {"amount": "0.1234567890123456789", "date": "2024-02-29",
         "category": "Transport"},
    ]
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT COUNT(*) FROM expenses").fetchone()[0] == 5


@pytest.mark.parametrize("amount", ["", "abc", "0", "-1", "NaN", "Infinity", "-Infinity", None])
def test_invalid_amount_is_not_saved(database, amount):
    with pytest.raises(ValueError, match="Amount"):
        register_expense(amount, "2026-12-04", "Food", database)
    assert list_expenses(database) == []


@pytest.mark.parametrize("expense_date", ["", "invalid", "2026-02-30", "2025-02-29", None])
def test_invalid_date_is_not_saved(database, expense_date):
    with pytest.raises(ValueError, match="Date"):
        register_expense("10", expense_date, "Food", database)
    assert list_expenses(database) == []


@pytest.mark.parametrize("category", ["", "  \t\n", None])
def test_empty_category_is_not_saved(database, category):
    with pytest.raises(ValueError, match="Category"):
        register_expense("10", "2026-12-04", category, database)
    assert list_expenses(database) == []

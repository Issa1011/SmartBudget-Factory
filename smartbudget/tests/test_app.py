from datetime import date
from functools import partial
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from smartbudget import expenses


APP_PATH = Path(__file__).resolve().parents[1] / "app.py"


@pytest.fixture
def app(monkeypatch, tmp_path):
    database = tmp_path / "app.sqlite3"
    # Redirect the actual storage functions to an isolated database.
    for name in ("initialize_database", "register_expense", "list_expenses"):
        monkeypatch.setattr(
            expenses, name, partial(getattr(expenses, name), database_path=database)
        )
    # Allow time for Streamlit's first dataframe dependency imports.
    return AppTest.from_file(str(APP_PATH), default_timeout=15).run()


def submit(app, amount="12.50", category="Food", expense_date=date(2026, 12, 4)):
    app.text_input[0].set_value(amount)
    app.date_input[0].set_value(expense_date)
    app.text_input[1].set_value(category)
    app.button[0].click().run()
    assert not app.exception


def test_register_display_and_persist(app):
    assert not app.exception
    assert app.info[0].value == "No expenses registered yet."
    submit(app)
    assert app.success[0].value == "Expense registered."
    submit(app, "8.25", "Transport", date(2026, 12, 3))
    expected = [
        {"Amount": "12.50", "Date": "2026-12-04", "Category": "Food"},
        {"Amount": "8.25", "Date": "2026-12-03", "Category": "Transport"},
    ]
    assert app.dataframe[0].value.to_dict("records") == expected
    fresh_app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    assert not fresh_app.exception
    assert fresh_app.dataframe[0].value.to_dict("records") == expected
    fresh_app.run()
    assert len(expenses.list_expenses()) == 2


@pytest.mark.parametrize("amount,category,expense_date,error", [
    ("abc", "Food", date(2026, 12, 4), "Amount"),
    ("0", "Food", date(2026, 12, 4), "Amount"),
    ("-5", "Food", date(2026, 12, 4), "Amount"),
    ("NaN", "Food", date(2026, 12, 4), "Amount"),
    ("10", "   ", date(2026, 12, 4), "Category"),
    ("10", "Food", None, "Date"),
])
def test_invalid_form_shows_error_without_saving(app, amount, category, expense_date, error):
    submit(app, amount, category, expense_date)
    assert error in app.error[0].value
    assert not app.success
    assert expenses.list_expenses() == []
    assert not app.dataframe

from calendar import monthrange
from datetime import date, timedelta
from functools import partial
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from smartbudget import budgets, expenses, income, savings


APP_PATH = Path(__file__).resolve().parents[1] / "app.py"


@pytest.fixture
def app(monkeypatch, tmp_path):
    database = tmp_path / "app.sqlite3"
    # Redirect the actual storage functions to an isolated database.
    for name in ("initialize_database", "register_expense", "list_expenses"):
        monkeypatch.setattr(
            expenses, name, partial(getattr(expenses, name), database_path=database)
        )
    for name in ("initialize_database", "register_income", "list_income"):
        monkeypatch.setattr(
            income, name, partial(getattr(income, name), database_path=database)
        )
    for name in ("save_budget", "monthly_totals"):
        monkeypatch.setattr(
            budgets, name, partial(getattr(budgets, name), database_path=database)
        )
    for name in ("load_goal", "save_goal"):
        monkeypatch.setattr(
            savings, name, partial(getattr(savings, name), database_path=database)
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


def submit_income(app, amount, category, income_date):
    app.text_input[2].set_value(amount)
    app.date_input[1].set_value(income_date)
    app.text_input[3].set_value(category)
    app.button[1].click().run()
    assert not app.exception


def test_income_registration_and_persistence(app):
    assert app.info[1].value == "No income registered yet."
    submit(app)
    submit_income(app, "1500.25", " Salary ", date(2026, 12, 4))

    expected = [{"Amount": "1500.25", "Date": "2026-12-04", "Category": "Salary"}]
    assert app.success[0].value == "Income registered."
    assert app.dataframe[1].value.to_dict("records") == expected

    fresh_app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    assert not fresh_app.exception
    assert fresh_app.dataframe[0].value.to_dict("records") == [
        {"Amount": "12.50", "Date": "2026-12-04", "Category": "Food"}
    ]
    assert fresh_app.dataframe[1].value.to_dict("records") == expected


@pytest.mark.parametrize("amount,category,income_date,error", [
    ("Infinity", "Salary", date(2026, 12, 4), "Amount"),
    ("10", "Salary", None, "Date"),
    ("10", "   ", date(2026, 12, 4), "Category"),
])
def test_invalid_income_is_not_saved(app, amount, category, income_date, error):
    submit_income(app, amount, category, income_date)
    assert error in app.error[0].value
    assert income.list_income() == []
    assert not app.dataframe


def test_monthly_budget_creation_update_and_expense_comparison(app):
    month = date.today().replace(day=1)
    last_month = month - timedelta(days=1)
    budgets.save_budget(last_month, "99")
    submit(app, "50.00", expense_date=last_month)
    submit(app, "0.10", expense_date=month)
    submit(app, "0.20", "Transport", month)
    submit_income(app, "100.00", "Salary", month)

    def metrics(current_app):
        values = {metric.label: metric.value for metric in current_app.metric}
        assert values.pop("Total income") == "100.00"
        assert values.pop("Total expenses") == "0.30"
        assert values.pop("Remaining balance") == "99.70"
        return values

    assert metrics(app) == {"Monthly expenses": "0.30"}
    app.text_input[4].set_value("0.25")
    app.button[2].click().run()
    assert not app.exception
    assert metrics(app) == {
        "Monthly expenses": "0.30", "Budget": "0.25", "Over budget": "0.05"
    }

    app.text_input[4].set_value("0.50")
    app.button[2].click().run()
    assert not app.exception
    fresh_app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    expected = {
        "Monthly expenses": "0.30", "Budget": "0.50", "Remaining budget": "0.20"
    }
    assert metrics(app) == metrics(fresh_app) == expected

    app.text_input[4].set_value("NaN")
    app.button[2].click().run()
    assert "Amount must be a positive number." in [error.value for error in app.error]
    assert metrics(app) == expected
    assert str(budgets.monthly_totals(last_month)[0]) == "99"


def test_overview_updates_on_submission_and_excludes_other_months(app):
    month = date.today().replace(day=1)

    def check(earned, spent, balance):
        values = {metric.label: metric.value for metric in app.metric}
        assert values["Total income"] == earned
        assert values["Total expenses"] == spent
        assert values["Remaining balance"] == balance

    check("0.00", "0.00", "0.00")
    submit_income(app, "50", "Salary", month - timedelta(days=1))
    submit(app, "25", expense_date=month + timedelta(days=31))
    check("0.00", "0.00", "0.00")
    submit(app, "12.50", expense_date=month)
    check("0.00", "12.50", "-12.50")
    submit_income(app, "20.10", "Salary", month)
    check("20.10", "12.50", "7.60")
    submit_income(app, "0.20", "Interest", month)
    check("20.30", "12.50", "7.80")


def test_current_month_overview_persists_across_sessions(app):
    first = date.today().replace(day=1)
    last = first.replace(day=monthrange(first.year, first.month)[1])
    for outside in (first - timedelta(days=1), last + timedelta(days=1)):
        submit_income(app, "50.00", "Salary", outside)
        submit(app, "25.00", expense_date=outside)

    submit_income(app, "20.10", "Salary", first)
    submit(app, "12.50", expense_date=first)
    submit_income(app, "0.20", "Interest", last)
    submit(app, "1.30", expense_date=last)

    def check_overview(session):
        assert not session.exception
        values = {metric.label: metric.value for metric in session.metric}
        assert values["Total income"] == "20.30"
        assert values["Total expenses"] == "13.80"
        assert values["Remaining balance"] == "6.50"

    check_overview(app)
    fresh_app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    check_overview(fresh_app)


def test_savings_goal_creation_update_and_persistence(app):
    def metrics(session):
        assert not session.exception
        return [metric.value for metric in session.metric][-4:]

    app.text_input[5].set_value("100")
    app.button[3].click().run()
    assert metrics(app) == ["100", "0.00", "100.00", "0.00%"]

    app.text_input[6].set_value("25.50")
    app.button[3].click().run()
    assert metrics(app) == ["100", "25.50", "74.50", "25.50%"]

    app.text_input[5].set_value("20")
    app.button[3].click().run()
    fresh = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    assert metrics(app) == metrics(fresh) == ["20", "25.50", "0.00", "127.50%"]


@pytest.mark.parametrize("target,saved", [
    ("0", "0"), ("-1", "0"), ("", "0"), ("NaN", "0"),
    ("20", "-1"), ("20", "Infinity"), ("20", "abc"), ("20", ""),
])
def test_invalid_goal_keeps_previous_values(app, target, saved):
    savings.save_goal("100", "10")
    app.run()
    app.text_input[5].set_value(target)
    app.text_input[6].set_value(saved)
    app.button[3].click().run()
    assert not app.exception
    assert app.error
    assert savings.load_goal() == (100, 10)

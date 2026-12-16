# SmartBudget

A small Streamlit application with local SQLite persistence for expenses,
income, monthly budgets, the current month's financial overview and one
savings goal.

From the repository root:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r smartbudget/requirements-dev.txt
.venv/bin/python -m streamlit run smartbudget/app.py
```

Register expenses/income with a positive amount, date and free-text category.
Use a decimal point for amounts. Invalid input is rejected without saving.
The overview shows this month's income, expenses and remaining balance.
Monthly budgets compare the selected month's spending with its budget.

The savings form creates or updates one target (strictly positive) and a saved
amount (zero or greater). It shows remaining money and progress. Above-target
savings display more than 100% and zero remaining. Percentages use Decimal
rounding to two places.

The app creates `smartbudget/db.sqlite3` on first use and retains data after
restart. Amounts are decimal text; dates use ISO format. The database is ignored
by Git. This is a local application, with no user accounts or cloud sync.

```sh
.venv/bin/python -m pytest smartbudget/tests -q -p no:cacheprovider
```

Tests use temporary databases and do not change saved application data.
For factory setup and all tests, see the [project README](../README.md).

# SmartBudget

From the repository root, create an environment and install dependencies:

```sh
python3 -m venv smartbudget/.venv
source smartbudget/.venv/bin/activate
python -m pip install -r smartbudget/requirements-dev.txt
python -m streamlit run smartbudget/app.py
```

Enter a positive amount (use a decimal point), select a date, enter a category,
and click **Register expense**. Saved expenses appear below the form.
Invalid entries show an error and are not saved.

The app creates `smartbudget/db.sqlite3` on first use. Expenses remain there
after restarting the app. Amounts are stored as decimal text to avoid floating
point rounding. Dates are stored in ISO format and categories are free text.
The database is ignored by the repository's existing `.gitignore`.

Run the functional tests from the repository root:

```sh
python -m pytest smartbudget/tests -q
```

Tests use temporary databases and do not change your saved expenses.

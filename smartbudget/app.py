"""Run from the repository root: python -m streamlit run smartbudget/app.py."""

import sqlite3
import streamlit as st

from smartbudget.expenses import initialize_database, list_expenses, register_expense


def main():
    st.title("SmartBudget")
    st.header("Register an expense")

    try:
        initialize_database()
    except sqlite3.Error:
        st.error("Could not open the expense database. Please try again.")
        return

    with st.form("expense"):
        amount = st.text_input("Amount", placeholder="For example, 12.50")
        expense_date = st.date_input("Date")
        category = st.text_input("Category")
        submitted = st.form_submit_button("Register expense")

    if submitted:
        try:
            register_expense(amount, expense_date, category)
        except ValueError as error:
            st.error(str(error))
        except sqlite3.Error:
            st.error("Could not save the expense. Please try again.")
        else:
            st.success("Expense registered.")

    st.header("Registered expenses")
    try:
        expenses = list_expenses()
    except sqlite3.Error:
        st.error("Could not load expenses. Please try again.")
        return
    if expenses:
        st.dataframe(
            [{"Amount": row["amount"], "Date": row["date"],
              "Category": row["category"]} for row in expenses],
            hide_index=True,
        )
    else:
        st.info("No expenses registered yet.")


if __name__ == "__main__":
    main()

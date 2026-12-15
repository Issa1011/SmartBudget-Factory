"""Run from the repository root: python -m streamlit run smartbudget/app.py."""

from datetime import date
from decimal import Decimal
import sqlite3
import streamlit as st

from smartbudget import budgets, income, savings
from smartbudget.expenses import initialize_database, list_expenses, register_expense


def main():
    st.title("SmartBudget")
    overview = st.container()
    expenses = show_expenses()
    entries = show_income()
    if expenses is not None and entries is not None:
        with overview:
            show_overview(entries, expenses)
    show_monthly_budget()
    show_savings_goal()


def show_savings_goal():
    st.header("Savings goal")
    try:
        goal = savings.load_goal()
    except sqlite3.Error:
        st.error("Could not load the savings goal. Please try again.")
        return

    with st.form("savings-goal"):
        target_input = st.text_input(
            "Target amount", format(goal[0], "f") if goal else ""
        )
        saved_input = st.text_input(
            "Current saved amount", format(goal[1], "f") if goal else "0.00"
        )
        submitted = st.form_submit_button(
            "Update savings goal" if goal else "Create savings goal"
        )

    if submitted:
        try:
            savings.save_goal(target_input, saved_input)
        except ValueError as error:
            st.error(str(error))
        except sqlite3.Error:
            st.error("Could not save the savings goal. Please try again.")
        else:
            st.rerun()

    if goal:
        target, saved = goal
        remaining = max(target - saved, Decimal("0.00"))
        st.metric("Target amount", format(target, "f"))
        st.metric("Current saved amount", format(saved, "f"))
        st.metric("Remaining amount", format(remaining, "f"))
        st.metric("Progress", f"{saved / target:.2%}")


def show_overview(entries, expenses):
    today = date.today()
    prefix = today.strftime("%Y-%m-")

    def total(rows):
        return sum(
            (Decimal(row["amount"]) for row in rows if row["date"].startswith(prefix)),
            Decimal("0.00"),
        )

    earned = total(entries)
    spent = total(expenses)
    st.header(f"Financial overview for {today:%B %Y}")
    income_column, expense_column, balance_column = st.columns(3)
    income_column.metric("Total income", format(earned, "f"))
    expense_column.metric("Total expenses", format(spent, "f"))
    balance_column.metric("Remaining balance", format(earned - spent, "f"))


def show_monthly_budget():
    month = date.today().replace(day=1)
    st.header(f"Monthly budget for {month:%B %Y}")

    try:
        budget, spent = budgets.monthly_totals(month)
    except sqlite3.Error:
        st.error("Could not load the monthly budget. Please try again.")
        return

    with st.form(f"budget-{month:%Y-%m}"):
        amount = st.text_input(
            "Monthly budget amount", value="" if budget is None else format(budget, "f")
        )
        submitted = st.form_submit_button(
            "Create budget" if budget is None else "Update budget"
        )

    if submitted:
        try:
            budgets.save_budget(month, amount)
        except ValueError as error:
            st.error(str(error))
        except sqlite3.Error:
            st.error("Could not save the monthly budget. Please try again.")
        else:
            st.rerun()

    st.metric("Monthly expenses", format(spent, "f"))
    if budget is not None:
        st.metric("Budget", format(budget, "f"))
        remaining = budget - spent
        if remaining < 0:
            st.metric("Over budget", format(-remaining, "f"))
        else:
            st.metric("Remaining budget", format(remaining, "f"))


def show_expenses():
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
    return expenses


def show_income():
    st.header("Register income")

    try:
        income.initialize_database()
    except sqlite3.Error:
        st.error("Could not open income database. Please try again.")
        return

    with st.form("income"):
        amount = st.text_input("Amount", placeholder="For example, 1500.00")
        income_date = st.date_input("Date")
        category = st.text_input("Category")
        submitted = st.form_submit_button("Register income")

    if submitted:
        try:
            income.register_income(amount, income_date, category)
        except ValueError as error:
            st.error(str(error))
        except sqlite3.Error:
            st.error("Could not save income. Please try again.")
        else:
            st.success("Income registered.")

    st.header("Registered income")
    try:
        entries = income.list_income()
    except sqlite3.Error:
        st.error("Could not load income. Please try again.")
        return
    if entries:
        st.dataframe(
            [{"Amount": row["amount"], "Date": row["date"],
              "Category": row["category"]} for row in entries],
            hide_index=True,
        )
    else:
        st.info("No income registered yet.")
    return entries


if __name__ == "__main__":
    main()

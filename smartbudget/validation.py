"""Validate fields shared by expense and income registrations."""

from datetime import date
from decimal import Decimal, InvalidOperation


def validate_amount(amount):
    try:
        number = Decimal(str(amount).strip())
    except InvalidOperation:
        raise ValueError("Amount must be a positive number.") from None
    if not number.is_finite() or number <= 0:
        raise ValueError("Amount must be a positive number.")
    return number


def validate_registration(amount, entry_date, category):
    number = validate_amount(amount)

    try:
        valid_date = date.fromisoformat(str(entry_date))
    except ValueError:
        raise ValueError("Date must be a valid date (YYYY-MM-DD).") from None

    if not isinstance(category, str) or not category.strip():
        raise ValueError("Category must not be empty.")

    return str(number), valid_date.isoformat(), category.strip()

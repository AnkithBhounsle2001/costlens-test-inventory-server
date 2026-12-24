"""Inventory rules, kept apart from HTTP and the database so they can be tested on their own."""
import re

SKU = re.compile(r"^[A-Z0-9-]{3,32}$")
MAX_NAME = 100
LIST_LIMIT = 50


class Invalid(ValueError):
    """The request breaks a rule; the message says which."""


def _whole_number(value, field, allow_negative=False):
    if isinstance(value, bool) or not isinstance(value, int):
        raise Invalid(f"{field} must be a whole number")
    if value < 0 and not allow_negative:
        raise Invalid(f"{field} must not be negative")
    return value


def check_sku(sku):
    if not isinstance(sku, str) or not SKU.match(sku):
        raise Invalid("sku must be 3 to 32 capital letters, digits or hyphens")
    return sku


def new_item(body):
    """Validate a new stock item and return the fields to store."""
    if not isinstance(body, dict):
        raise Invalid("send a JSON object")
    name = body.get("name")
    if not isinstance(name, str) or not name.strip() or len(name) > MAX_NAME:
        raise Invalid(f"name must be 1 to {MAX_NAME} characters")
    return {
        "sku": check_sku(body.get("sku")),
        "name": name.strip(),
        "quantity": _whole_number(body.get("quantity", 0), "quantity"),
        "reorder_level": _whole_number(body.get("reorder_level", 0), "reorder_level"),
    }


def adjustment(body):
    """Validate a stock change: a positive delta receives stock, a negative one ships it."""
    if not isinstance(body, dict):
        raise Invalid("send a JSON object")
    delta = _whole_number(body.get("delta"), "delta", allow_negative=True)
    if delta == 0:
        raise Invalid("delta must not be 0")
    return delta


def public(row):
    """A stored row as the API returns it."""
    sku, name, quantity, reorder_level, updated_at = row
    return {
        "sku": sku,
        "name": name,
        "quantity": quantity,
        "reorder_level": reorder_level,
        "low_stock": quantity <= reorder_level,
        "updated_at": updated_at.isoformat(),
    }

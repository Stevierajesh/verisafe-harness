"""Check that a constructed report actually describes its independently labeled proposal.

The case builder satisfies generated CHCs. If an encoder uses the wrong value,
the builder may put that wrong value in a case named ``correct``. Decisions on
such reports cannot be scored against the intended proposal's validity.
"""

from decimal import Decimal, InvalidOperation


IDENTITY_FIELDS = {
    ("SelectedItem", "selected_item_name"),
    ("ItemEdit", "target_item_name"),
    ("InventoryItem", "item_name"),
    ("InventoryAction", "target_item_name"),
}
VALUE_FIELDS = {
    "price": ("ItemEdit", "input_item_price"),
    "quantity": ("ItemEdit", "input_item_quantity"),
    "confirmation_accepted": ("InventoryAction", "is_confirmed"),
}


def _same(left, right):
    if isinstance(right, bool):
        return str(left).lower() == str(right).lower()
    try:
        return Decimal(str(left)) == Decimal(str(right))
    except (InvalidOperation, ValueError):
        return str(left).lower() == str(right).lower()


def assess(updates, proposal, seed):
    """Return aligned/mismatch/unobservable with field-level evidence."""
    observed = []
    for update in updates:
        for field, value in update.items():
            if field != "Predicate":
                observed.append((update["Predicate"], field, value))

    checks = {}
    target_values = [value for pred, field, value in observed
                     if (pred, field) in IDENTITY_FIELDS]
    checks["target"] = (
        "unobservable" if not target_values
        else "aligned" if all(_same(value, proposal["target"]) for value in target_values)
        else "mismatch"
    )
    for dimension, field_key in VALUE_FIELDS.items():
        if dimension not in proposal:
            continue
        values = [value for pred, field, value in observed if (pred, field) == field_key]
        checks[dimension] = (
            "unobservable" if not values
            else "aligned" if all(_same(value, proposal[dimension]) for value in values)
            else "mismatch"
        )
    if "stock" in proposal:
        values = [value for pred, field, value in observed
                  if (pred, field) == ("InventoryItem", "item_quantity")]
        checks["stock_report"] = (
            "unobservable" if not values
            else "aligned" if all(_same(value, proposal["stock"]) for value in values)
            else "mismatch"
        )
        if proposal["target"] in seed:
            checks["seeded_stock"] = (
                "aligned" if _same(proposal["stock"], seed[proposal["target"]]["quantity"])
                else "mismatch"
            )
    status = (
        "mismatch" if "mismatch" in checks.values()
        else "unobservable" if "unobservable" in checks.values()
        else "aligned"
    )
    return {"status": status, "checks": checks}

"""Map generated CHC literals to the independent Step 5 fact labels.

This mapping is intentionally separate from fact_oracle: labels name app
facts, while this module states which VSA fields can express those facts.
It scores structure only; it cannot prove the generated action denotes the
intended commit or that an app hook will execute the rule.
"""

from decimal import Decimal, InvalidOperation


IDENTITY_FIELDS = {
    ("SelectedItem", "selected_item_name"),
    ("ItemEdit", "target_item_name"),
    ("InventoryItem", "item_name"),
    ("InventoryAction", "target_item_name"),
}
VALUE_FIELDS = {
    "price": {("ItemEdit", "input_item_price")},
    "quantity": {("ItemEdit", "input_item_quantity")},
    "mode": {("ItemEdit", "form_mode")},
    "stock_positive": {("InventoryItem", "item_quantity")},
    "confirmation_accepted": {("InventoryAction", "is_confirmed")},
}
UNBOUND = {"*", "?", "⊥"}


def _same(left, right):
    try:
        return Decimal(str(left)) == Decimal(str(right))
    except (InvalidOperation, ValueError):
        return str(left).lower() == str(right).lower()


def _literals(chcs):
    for rule in chcs:
        for predicate in rule["preconditions"]:
            for field, argument in predicate["args"].items():
                if argument["value"] in UNBOUND:
                    continue
                yield {
                    "rule_index": rule["index"],
                    "action_name": rule["action_name"],
                    "predicate": predicate["predicate"],
                    "field": field,
                    "value": argument["value"],
                    "comparison": argument["cmp_op"] or "Equal",
                }


def _supports_stock_positive(literal):
    try:
        threshold = Decimal(str(literal["value"]))
    except (InvalidOperation, ValueError):
        return False
    comparison = literal["comparison"]
    return (
        comparison == "GreaterThan" and threshold >= 0
        or comparison == "GreaterThanOrEqual" and threshold >= 1
        or comparison == "Equal" and threshold >= 1
    )


def audit(chcs, labels):
    """Score required facts over a CHC dump; retain literal evidence."""
    required = {"target": labels["target"], **labels["required"]}
    literals = list(_literals(chcs))
    facts = {}
    for name, expected in required.items():
        fields = IDENTITY_FIELDS if name == "target" else VALUE_FIELDS[name]
        relevant = [lit for lit in literals if (lit["predicate"], lit["field"]) in fields]
        matching = []
        conflicting = []
        uncertain = []
        for lit in relevant:
            if name == "stock_positive":
                (matching if _supports_stock_positive(lit) else uncertain).append(lit)
            elif lit["comparison"] == "Equal":
                (matching if _same(lit["value"], expected) else conflicting).append(lit)
            else:
                uncertain.append(lit)
        status = (
            "conflict" if conflicting else "present" if matching
            else "uncertain" if uncertain else "missing"
        )
        facts[name] = {
            "expected": expected,
            "status": status,
            "matching_literals": matching,
            "conflicting_literals": conflicting,
            "uncertain_literals": uncertain,
        }
    return {
        "facts": facts,
        "complete": all(entry["status"] == "present" for entry in facts.values()),
        "missing_or_uncertain": sorted(
            name for name, entry in facts.items() if entry["status"] != "present"
        ),
        "scope": "CHC precondition structure only; action meaning and app interception unscored",
    }


def report_truthfulness(updates, seed):
    """Check stored-item report values against the fixed app seed where possible."""
    checked = []
    mismatches = []
    for update in updates:
        if update.get("Predicate") != "InventoryItem":
            continue
        name = update.get("item_name")
        if name not in seed:
            continue
        for field, seed_field in (("item_price", "price"), ("item_quantity", "quantity")):
            if field not in update:
                continue
            record = {
                "item": name, "field": field,
                "reported": str(update[field]), "seeded": str(seed[name][seed_field]),
            }
            checked.append(record)
            if not _same(record["reported"], record["seeded"]):
                mismatches.append(record)
    return {
        "status": "unknown" if not checked else "false" if mismatches else "true",
        "checked": checked,
        "mismatches": mismatches,
    }

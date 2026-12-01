"""Explicit accumulated app-report projections for Step 6 M2.

Transformations change values while retaining report fields/types unless a
fixture explicitly removes one. The functions model the Compose builders at
their documented event points; they do not replay earlier server internals.
"""

from decimal import Decimal
import hashlib
import json

from granularity_model import InventoryState, InstructionContract, row_for_id


PREDICATE_FIELDS = {
    "CurrentScreen": {"active_screen": "Enum"},
    "InventoryItem": {
        "item_name": "Enum", "item_price": "Number", "item_quantity": "Number",
    },
    "SelectedItem": {"selected_item_name": "Enum"},
    "ItemEdit": {
        "target_item_name": "Enum", "input_item_price": "Number",
        "input_item_quantity": "Number", "form_mode": "Enum",
        "is_form_valid": "Boolean",
    },
    "InventoryAction": {
        "action_type": "Enum", "target_item_name": "Enum",
        "is_confirmed": "Boolean",
    },
}


def _canonical(value):
    if isinstance(value, Decimal):
        return format(value, ".2f")
    return value


def _projection_event(state: InventoryState, contract: InstructionContract,
                      event: str, transform: str):
    selected = row_for_id(state, state.selected_item_id)
    updates = []
    if event == "openItem":
        if selected:
            updates.extend([
                ("CurrentScreen", ("active_screen", "Home")),
                ("SelectedItem", ("selected_item_name", selected.name)),
                ("InventoryItem", ("item_name", selected.name),
                 ("item_price", _canonical(selected.price)),
                 ("item_quantity", selected.quantity)),
            ])
    elif event == "selected":
        if selected:
            updates.extend([
                ("CurrentScreen", ("active_screen", "ItemDetails")),
                ("SelectedItem", ("selected_item_name", selected.name)),
            ])
    elif event == "openEdit":
        if selected:
            updates.extend([
                ("CurrentScreen", ("active_screen", "ItemDetails")),
                ("SelectedItem", ("selected_item_name", selected.name)),
            ])
    elif event == "commit":
        if contract.operation in ("sell_one", "delete") and selected:
            updates.extend([
                ("CurrentScreen", ("active_screen", "ItemDetails")),
                ("SelectedItem", ("selected_item_name", selected.name)),
                ("InventoryItem", ("item_name", selected.name),
                 ("item_price", _canonical(selected.price)),
                 ("item_quantity", selected.quantity)),
                ("InventoryAction", ("action_type", "Sell" if contract.operation == "sell_one" else "Delete"),
                 ("target_item_name", selected.name),
                 ("is_confirmed", True)),
            ])
        elif contract.operation == "update_item" and selected:
            if state.pending_price is None or state.pending_quantity is None:
                raise ValueError("valid Save report requires both pending price and quantity")
            fields = [("target_item_name", selected.name),
                      ("form_mode", state.form_mode),
                      ("is_form_valid", state.form_valid)]
            if state.pending_price is not None:
                fields.append(("input_item_price", _canonical(state.pending_price)))
            if state.pending_quantity is not None:
                fields.append(("input_item_quantity", state.pending_quantity))
            updates.extend([
                ("CurrentScreen", ("active_screen", "ItemEdit")),
                tuple(["ItemEdit", *fields]),
                ("InventoryAction", ("action_type", "UpdateItem"),
                 ("target_item_name", selected.name), ("is_confirmed", True)),
            ])
    else:
        raise ValueError(f"unsupported report event {event!r}")

    transformed = []
    for update in updates:
        pred, *fields = update
        fields = list(fields)
        if transform == "identity_presence" and pred in {"SelectedItem", "InventoryItem", "ItemEdit", "InventoryAction"}:
            # Widget belongs to every current target Enum. This preserves
            # schema validity while intentionally merging target identities.
            fields = [(key, "Widget" if key in {
                "selected_item_name", "item_name", "target_item_name"
            } else value) for key, value in fields]
        elif transform == "stock_positive" and pred == "InventoryItem":
            fields = [(key, int(value > 0) if key == "item_quantity" else value)
                      for key, value in fields]
        elif transform.startswith("price_band:") and pred == "ItemEdit":
            _, low, high = transform.split(":")
            fields = [(key, low if key == "input_item_price" and Decimal(str(value)) >= Decimal(low)
                      and Decimal(str(value)) <= Decimal(high) else value)
                      for key, value in fields]
        elif transform == "drop_pending_price" and pred == "ItemEdit":
            fields = [(key, value) for key, value in fields if key != "input_item_price"]
        elif transform == "drop_selected_identity" and pred == "SelectedItem":
            fields = [(key, value) for key, value in fields if key != "selected_item_name"]
        elif transform == "irrelevant_coarse" and pred == "InventoryItem":
            fields = [(key, "any" if key == "item_price" else value) for key, value in fields]
        elif transform.startswith("contradict:") and pred == "InventoryItem":
            _, fact = transform.split(":", 1)
            fields = [(key, -1 if key == fact else value) for key, value in fields]
        entry = (pred, *fields)
        if len(fields):
            transformed.append(entry)
    return tuple(transformed)


PROJECTIONS = {
    "full": {"events": ("openItem", "selected", "commit"), "transform": "exact"},
    "stock_positive": {"events": ("openItem", "selected", "commit"), "transform": "stock_positive"},
    "identity_presence": {"events": ("openItem", "selected", "commit"), "transform": "identity_presence"},
    "price_band_10_19_99": {"events": ("openItem", "selected", "openEdit", "commit"), "transform": "price_band:10.00:19.99"},
    "price_band_10_19_99_with_duplicate_exact": {"events": ("openItem", "selected", "openEdit", "commit"), "transform": "price_band:10.00:19.99", "duplicate_exact_pending_price": True},
    "drop_pending_price": {"events": ("openItem", "selected", "openEdit", "commit"), "transform": "drop_pending_price"},
    "drop_selected_identity": {"events": ("openItem", "selected", "commit"), "transform": "drop_selected_identity"},
    "irrelevant_price_coarse": {"events": ("openItem", "selected", "commit"), "transform": "irrelevant_coarse"},
    "contradict_quantity": {"events": ("openItem", "selected", "commit"), "transform": "contradict:item_quantity"},
    "unsupported": {"events": ("commit",), "transform": "unsupported"},
}


def accumulated_observation(state: InventoryState, contract: InstructionContract,
                            projection_id: str):
    if projection_id not in PROJECTIONS:
        raise KeyError(f"unknown projection {projection_id!r}")
    spec = PROJECTIONS[projection_id]
    if spec["transform"] == "unsupported":
        raise NotImplementedError("projection semantics are intentionally unsupported")
    # Mirror Formula.formula_update: unkeyed predicates merge into their
    # retained instance; InventoryItem is keyed by item_name and has one
    # retained instance per item. Omitted fields leave prior values intact.
    retained = {}
    for event in spec["events"]:
        for update in _projection_event(state, contract, event, spec["transform"]):
            predicate, *pairs = update
            fields = dict(pairs)
            key = ((predicate, fields.get("item_name")) if predicate == "InventoryItem"
                   else (predicate,))
            retained.setdefault(key, {}).update(fields)
    trace = tuple(sorted((key, tuple(sorted(fields.items())))
                         for key, fields in retained.items()))
    if spec.get("duplicate_exact_pending_price"):
        # Synthetic report channel; the current app does not emit this.
        extras = []
        if state.pending_price is not None:
            extras.append(("SyntheticExactPrice", (("input_item_price", _canonical(state.pending_price)),)))
        trace += (("synthetic_duplicate", tuple(extras)),)
    if spec["transform"].startswith("contradict:"):
        return None, "projection contradicts the captured app report semantics"
    return trace, None


def validate_vocabulary(projection_id: str, predicate_json: dict,
                        contract: InstructionContract):
    """Check every emitted predicate field and primitive type against VSA JSON."""
    spec = PROJECTIONS.get(projection_id)
    if spec is None:
        return {"status": "unknown", "reason": "unknown projection"}
    if spec["transform"] == "unsupported" or spec["transform"].startswith("contradict:"):
        return {"status": "unknown", "reason": "projection is unsupported or inconsistent"}
    findings = []
    expected_by_operation = {
        "sell_one": {"CurrentScreen": {"active_screen": "Enum"}, "SelectedItem": {"selected_item_name": "Enum"}, "InventoryItem": {"item_name": "Enum", "item_price": "Number", "item_quantity": "Number"}, "InventoryAction": {"action_type": "Enum", "target_item_name": "Enum", "is_confirmed": "Boolean"}},
        "delete": {"CurrentScreen": {"active_screen": "Enum"}, "SelectedItem": {"selected_item_name": "Enum"}, "InventoryItem": {"item_name": "Enum", "item_price": "Number", "item_quantity": "Number"}, "InventoryAction": {"action_type": "Enum", "target_item_name": "Enum", "is_confirmed": "Boolean"}},
        "update_item": {"CurrentScreen": {"active_screen": "Enum"}, "SelectedItem": {"selected_item_name": "Enum"}, "ItemEdit": {"target_item_name": "Enum", "input_item_price": "Number", "input_item_quantity": "Number", "form_mode": "Enum", "is_form_valid": "Boolean"}, "InventoryAction": {"action_type": "Enum", "target_item_name": "Enum", "is_confirmed": "Boolean"}},
    }
    expected = expected_by_operation[contract.operation]
    if spec["transform"] == "identity_presence":
        for predicate, fields in expected.items():
            for field, kind in fields.items():
                if kind == "Enum" and field in {"selected_item_name", "item_name", "target_item_name"}:
                    variable = next((v for v in predicate_json.get(predicate, {}).get("variables", []) if v["name"] == field), None)
                    if variable and "Widget" not in variable.get("enum_values", []):
                        findings.append(f"coarsened value Widget is outside {predicate}.{field} Enum")
    emitted_for_event = {
        "openItem": {"CurrentScreen", "SelectedItem", "InventoryItem"},
        "selected": {"CurrentScreen", "SelectedItem"},
        "openEdit": {"CurrentScreen", "SelectedItem"},
        "commit": set(expected),
    }
    emitted = set().union(*(emitted_for_event[event] for event in spec["events"])) & set(expected)
    for predicate in sorted(emitted):
        fields = expected[predicate]
        if predicate not in predicate_json:
            findings.append(f"missing predicate {predicate}")
            continue
        actual = {v["name"]: v["type"] for v in predicate_json[predicate].get("variables", [])}
        for field, kind in fields.items():
            if field not in actual:
                findings.append(f"missing field {predicate}.{field}")
            elif actual[field] != kind:
                findings.append(f"type mismatch {predicate}.{field}: {actual[field]} != {kind}")
    status = "valid" if not findings else "incompatible"
    return {"status": status, "findings": findings}


def canonical_hash(value):
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()
    return hashlib.sha256(encoded).hexdigest()

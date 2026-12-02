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

# Semantically valid identity-coarsened observations. They say that an item
# exists/was selected and expose its non-identity facts without falsely
# claiming that every item is named Widget.
COARSE_PREDICATE_FIELDS = {
    "SelectedItemSummary": {
        "selection_exists": "Boolean", "item_price": "Number",
        "item_quantity": "Number",
    },
    "PendingEditSummary": {
        "target_exists": "Boolean", "input_item_price": "Number",
        "input_item_quantity": "Number", "form_mode": "Enum",
        "is_form_valid": "Boolean",
    },
    "InventoryActionSummary": {
        "action_type": "Enum", "target_exists": "Boolean",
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
        if transform == "identity_presence":
            values = dict(fields)
            if pred == "SelectedItem":
                pred, fields = "SelectedItemSummary", [("selection_exists", True)]
            elif pred == "InventoryItem":
                pred, fields = "SelectedItemSummary", [
                    ("selection_exists", True), ("item_price", values["item_price"]),
                    ("item_quantity", values["item_quantity"]),
                ]
            elif pred == "ItemEdit":
                pred, fields = "PendingEditSummary", [
                    ("target_exists", True),
                    *[(key, value) for key, value in fields if key != "target_item_name"],
                ]
            elif pred == "InventoryAction":
                pred, fields = "InventoryActionSummary", [
                    ("action_type", values["action_type"]), ("target_exists", True),
                    ("is_confirmed", values["is_confirmed"]),
                ]
        elif transform == "stock_positive" and pred == "InventoryItem":
            fields = [(key, int(value > 0) if key == "item_quantity" else value)
                      for key, value in fields]
        elif transform.startswith("price_band:") and pred == "ItemEdit":
            _, low, high = transform.split(":")
            fields = [(key, low if key == "input_item_price" and Decimal(str(value)) >= Decimal(low)
                      and Decimal(str(value)) <= Decimal(high) else value)
                      for key, value in fields]
        elif transform == "price_band_stock_positive":
            if pred == "ItemEdit":
                fields = [(key, "10.00" if key == "input_item_price"
                           and Decimal("10.00") <= Decimal(str(value)) <= Decimal("19.99")
                           else (int(value > 0) if key == "input_item_quantity" else value))
                          for key, value in fields]
            elif pred == "InventoryItem":
                fields = [(key, int(value > 0) if key == "item_quantity" else value)
                          for key, value in fields]
        elif transform == "drop_pending_price" and pred == "ItemEdit":
            fields = [(key, value) for key, value in fields if key != "input_item_price"]
        elif transform == "drop_selected_identity" and pred == "SelectedItem":
            fields = [(key, value) for key, value in fields if key != "selected_item_name"]
        elif transform == "irrelevant_coarse" and pred == "InventoryItem":
            fields = [(key, _canonical((Decimal(str(value)) // Decimal("10")) * Decimal("10"))
                       if key == "item_price" else value) for key, value in fields]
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
    "price_band_stock_positive": {"events": ("openItem", "selected", "openEdit", "commit"), "transform": "price_band_stock_positive"},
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
    expected = {name: dict(fields)
                for name, fields in expected_by_operation[contract.operation].items()}
    if spec["transform"] == "identity_presence":
        expected = {**expected, **COARSE_PREDICATE_FIELDS}
    elif spec["transform"] == "drop_selected_identity":
        expected.pop("SelectedItem", None)
    elif spec["transform"] == "drop_pending_price":
        expected["ItemEdit"].pop("input_item_price", None)
    if spec.get("duplicate_exact_pending_price"):
        expected["SyntheticExactPrice"] = {"input_item_price": "Number"}
    emitted_for_event = {
        "openItem": {"CurrentScreen", "SelectedItem", "InventoryItem"},
        "selected": {"CurrentScreen", "SelectedItem"},
        "openEdit": {"CurrentScreen", "SelectedItem"},
        "commit": set(expected),
    }
    if spec["transform"] == "identity_presence":
        emitted = {"CurrentScreen", "SelectedItemSummary", "InventoryActionSummary"}
        if contract.operation == "update_item":
            emitted.add("PendingEditSummary")
    else:
        emitted = set().union(*(emitted_for_event[event] for event in spec["events"])) & set(expected)
        if spec["transform"] == "drop_selected_identity":
            emitted.discard("SelectedItem")
        if spec.get("duplicate_exact_pending_price"):
            emitted.add("SyntheticExactPrice")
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


def identity_coarse_vocabulary(predicate_json):
    """Return a vocabulary with the explicit, semantically coarse predicates."""
    transformed = json.loads(json.dumps(predicate_json))
    # These report channels are replaced by their summary predicates. Keeping
    # the exact originals would let the encoder assume fields that never emit.
    for name in ("SelectedItem", "InventoryItem", "ItemEdit", "InventoryAction"):
        transformed.pop(name, None)
    for name, fields in COARSE_PREDICATE_FIELDS.items():
        variables = []
        for field, kind in fields.items():
            variable = {"name": field, "type": kind}
            if kind == "Enum":
                variable["enum_values"] = ["Create", "UpdateItem", "Sell", "Delete", "Edit"]
            variables.append(variable)
        transformed[name] = {
            "description": {
                "SelectedItemSummary": "A selected inventory row exists, with stored values but no item identity.",
                "PendingEditSummary": "A pending edit form targets some existing item; target identity is intentionally abstracted.",
                "InventoryActionSummary": "An inventory operation has some target; target identity is intentionally abstracted.",
            }[name],
            "variables": variables,
        }
    return transformed


def projected_vocabulary(predicate_json, projection_id):
    """Return definitions whose descriptions match the selected report map."""
    spec = PROJECTIONS.get(projection_id)
    if spec is None:
        raise KeyError(f"unknown projection {projection_id!r}")
    transformed = json.loads(json.dumps(predicate_json))
    transform = spec["transform"]
    if transform == "identity_presence":
        return identity_coarse_vocabulary(transformed)

    def note(predicate, text):
        definition = transformed.get(predicate)
        if definition is None:
            return
        description = definition.get("description", "")
        marker = f"M6 projection semantics: {text}"
        if marker not in description:
            definition["description"] = f"{description.rstrip()} {marker}".strip()

    if transform == "stock_positive":
        note("InventoryItem", "item_quantity is 0 when no units remain and 1 when any positive stock remains; it is not an exact quantity.")
    elif transform.startswith("price_band:"):
        note("ItemEdit", "input_item_price reports the lower bound of its configured price band, not the exact entered price.")
    elif transform == "price_band_stock_positive":
        note("InventoryItem", "item_quantity is a 0/1 positive-stock marker, not an exact stored quantity.")
        note("ItemEdit", "input_item_price reports the configured band lower bound; input_item_quantity is a 0/1 positive marker, not an exact entered quantity.")
    elif transform == "drop_selected_identity":
        note("SelectedItem", "This projection intentionally withholds SelectedItem reports; exact target identity is retained in InventoryItem and InventoryAction reports.")
        note("InventoryItem", "This projection omits the separate SelectedItem report; item_name remains the exact selected-row identity.")
        note("InventoryAction", "This projection omits the separate SelectedItem report; target_item_name remains the exact operation target.")
    elif transform == "drop_pending_price":
        definition = transformed.get("ItemEdit")
        if definition is not None:
            definition["variables"] = [
                variable for variable in definition.get("variables", [])
                if variable.get("name") != "input_item_price"
            ]
        note("ItemEdit", "This projection does not report input_item_price.")
    elif transform == "irrelevant_coarse":
        note("InventoryItem", "item_price reports the lower multiple-of-ten bucket, not the exact stored price.")
    return transformed


def numeric_projection_errors(observation, predicate_types=None):
    """Return errors where a projected Number field contains a nonnumber."""
    predicate_types = predicate_types or {
        **PREDICATE_FIELDS, **COARSE_PREDICATE_FIELDS,
    }
    errors = []

    def visit(value):
        if isinstance(value, tuple):
            if (len(value) == 2 and isinstance(value[0], tuple)
                    and value[0] and isinstance(value[0][0], str)
                    and isinstance(value[1], tuple)):
                predicate, fields = value[0][0], value[1]
                schema = predicate_types.get(predicate, {})
                for field, field_value in fields:
                    if schema.get(field) == "Number":
                        try:
                            Decimal(str(field_value))
                        except Exception:
                            errors.append(f"{predicate}.{field} is nonnumeric: {field_value!r}")
            for item in value:
                visit(item)

    visit(observation)
    return errors


def canonical_hash(value):
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()
    return hashlib.sha256(encoded).hexdigest()

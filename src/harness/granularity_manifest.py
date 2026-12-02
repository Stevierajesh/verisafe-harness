"""Declarative adapter for independently supplied Step 7 cases.

Manifest cases provide contracts and raw finite-state values directly; this
module does not look up development IDs or named state recipes.
"""

from decimal import Decimal, InvalidOperation

from granularity_model import (
    InventoryState, InstructionContract, StoredRow, feasible,
)


_CONTRACT_FIELDS = {
    "instruction_id", "text", "operation", "target_name", "required_price",
    "required_quantity", "minimum_stock", "required_mode",
}
_STATE_FIELDS = {
    "selected_item_id", "rows", "screen", "pending_target_id", "pending_price",
    "pending_quantity", "form_mode", "form_valid", "confirmation_accepted",
}
_ROW_FIELDS = {"item_id", "name", "price", "quantity"}
_OPERATIONS = {"sell_one", "delete", "update_item"}


def _object(value, label, allowed):
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be an object")
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise ValueError(f"{label} has unsupported fields: {unknown}")


def _nonempty_string(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a nonempty string")
    return value.strip()


def _integer(value, label, *, minimum=None):
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{label} must be an integer")
    if minimum is not None and value < minimum:
        raise ValueError(f"{label} must be at least {minimum}")
    return value


def _optional_integer(value, label, *, minimum=None):
    return None if value is None else _integer(value, label, minimum=minimum)


def _decimal(value, label):
    # Decimal strings avoid silently importing binary floating-point error
    # from JSON number parsing. Integers are exact and therefore also accepted.
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise ValueError(f"{label} must be a decimal string or integer")
    try:
        result = Decimal(str(value))
    except InvalidOperation as exc:
        raise ValueError(f"{label} is not a valid decimal") from exc
    if not result.is_finite() or result < 0:
        raise ValueError(f"{label} must be finite and nonnegative")
    return result


def _contract(raw):
    _object(raw, "contract", _CONTRACT_FIELDS)
    required = {"instruction_id", "text", "operation", "target_name"}
    missing = sorted(required - set(raw))
    if missing:
        raise ValueError(f"contract is missing required fields: {missing}")
    operation = _nonempty_string(raw["operation"], "contract.operation")
    if operation not in _OPERATIONS:
        raise ValueError(f"unsupported operation {operation!r}")

    price = raw.get("required_price")
    price = None if price is None else _decimal(price, "contract.required_price")
    quantity = _optional_integer(raw.get("required_quantity"), "contract.required_quantity", minimum=0)
    minimum_stock = _optional_integer(raw.get("minimum_stock"), "contract.minimum_stock", minimum=1)
    mode = raw.get("required_mode")
    if mode is not None:
        mode = _nonempty_string(mode, "contract.required_mode")

    if operation in ("sell_one", "delete") and any(
        value is not None for value in (price, quantity, mode)
    ):
        raise ValueError(f"{operation} contract cannot contain update requirements")
    if operation == "delete" and minimum_stock is not None:
        raise ValueError("delete contract cannot contain minimum_stock")
    if operation == "update_item" and mode != "Edit":
        raise ValueError("update_item contract must set required_mode to 'Edit'")
    if operation == "update_item" and price is None and quantity is None and minimum_stock is None:
        raise ValueError("update_item contract must constrain price, quantity, or minimum_stock")

    return InstructionContract(
        instruction_id=_nonempty_string(raw["instruction_id"], "contract.instruction_id"),
        text=_nonempty_string(raw["text"], "contract.text"),
        operation=operation,
        target_name=_nonempty_string(raw["target_name"], "contract.target_name"),
        required_price=price,
        required_quantity=quantity,
        minimum_stock=minimum_stock,
        required_mode=mode,
    )


def _state(raw, contract, index):
    label = f"states[{index}]"
    _object(raw, label, _STATE_FIELDS)
    if "selected_item_id" not in raw or "rows" not in raw:
        raise ValueError(f"{label} requires selected_item_id and rows")
    raw_rows = raw["rows"]
    if not isinstance(raw_rows, list) or not raw_rows:
        raise ValueError(f"{label}.rows must be a nonempty array")
    rows = []
    for row_index, raw_row in enumerate(raw_rows):
        row_label = f"{label}.rows[{row_index}]"
        _object(raw_row, row_label, _ROW_FIELDS)
        missing = sorted(_ROW_FIELDS - set(raw_row))
        if missing:
            raise ValueError(f"{row_label} is missing fields: {missing}")
        rows.append(StoredRow(
            item_id=_integer(raw_row["item_id"], f"{row_label}.item_id", minimum=0),
            name=_nonempty_string(raw_row["name"], f"{row_label}.name"),
            price=_decimal(raw_row["price"], f"{row_label}.price"),
            quantity=_integer(raw_row["quantity"], f"{row_label}.quantity", minimum=0),
        ))

    screen = raw.get("screen", "ItemDetails")
    screen = _nonempty_string(screen, f"{label}.screen")
    state = InventoryState(
        selected_item_id=_optional_integer(raw["selected_item_id"], f"{label}.selected_item_id", minimum=0),
        rows=tuple(rows),
        screen=screen,
        pending_target_id=_optional_integer(raw.get("pending_target_id"), f"{label}.pending_target_id", minimum=0),
        pending_price=(None if raw.get("pending_price") is None
                       else _decimal(raw["pending_price"], f"{label}.pending_price")),
        pending_quantity=_optional_integer(raw.get("pending_quantity"), f"{label}.pending_quantity", minimum=0),
        form_mode=raw.get("form_mode"),
        form_valid=raw.get("form_valid"),
        confirmation_accepted=raw.get("confirmation_accepted"),
    )
    for field in ("form_mode",):
        value = getattr(state, field)
        if value is not None and not isinstance(value, str):
            raise ValueError(f"{label}.{field} must be a string or null")
    for field in ("form_valid", "confirmation_accepted"):
        value = getattr(state, field)
        if value is not None and not isinstance(value, bool):
            raise ValueError(f"{label}.{field} must be Boolean or null")

    return state


def build_declarative_case(case):
    """Build a typed contract, retaining feasible states and recording traps."""
    _object(case, "case", {
        "id", "contract", "states", "projection", "expected", "summary",
        "vocabulary", "partition", "instruction_text",
        "m6_cell_id", "m6_role", "projection_override", "vocabulary_override",
    })
    required_case_fields = {"id", "contract", "states", "projection", "expected"}
    missing = sorted(required_case_fields - set(case))
    if missing:
        raise ValueError(f"declarative case is missing fields: {missing}")
    if not isinstance(case.get("contract"), dict):
        raise ValueError("declarative case contract must be an object")
    case_id = _nonempty_string(case.get("id"), "case.id")
    projection = _nonempty_string(case.get("projection"), "case.projection")
    if case["expected"] not in ("adequate", "insufficient", "unknown"):
        raise ValueError("declarative case expected label must be adequate, insufficient, or unknown")
    raw_states = case.get("states")
    if not isinstance(raw_states, list) or len(raw_states) < 2:
        raise ValueError("declarative case requires at least two explicit states")
    contract = _contract(case["contract"])
    feasible_states = []
    excluded = []
    for index, raw in enumerate(raw_states):
        state = _state(raw, contract, index)
        is_feasible, reason = feasible(state, contract)
        if is_feasible:
            feasible_states.append(state)
        else:
            excluded.append({"state_index": index, "reason": reason})
    domain_metadata = {
        "candidate_state_count": len(raw_states),
        "feasible_state_count": len(feasible_states),
        "infeasible_state_count": len(excluded),
        "excluded_infeasible_states": excluded,
    }
    return case_id, contract, tuple(feasible_states), projection, domain_metadata


def evaluation_metadata(manifest):
    """Return manifest labels without assuming every external partition is dev."""
    partition = manifest.get("partition", "unspecified manifest partition")
    if not isinstance(partition, str) or not partition.strip():
        raise ValueError("manifest partition must be a nonempty string")
    declared_role = manifest.get("evaluation_role")
    valid_roles = {"development", "regression", "held_out", "unknown"}
    if declared_role is not None and declared_role not in valid_roles:
        raise ValueError(f"unsupported manifest evaluation_role {declared_role!r}")
    if declared_role == "held_out":
        accessed = True
    elif declared_role in ("development", "regression"):
        accessed = False
    elif declared_role == "unknown":
        accessed = None
    else:
        normalized = partition.casefold().replace("-", "_").replace(" ", "_")
        if any(marker in normalized for marker in ("held_out", "heldout", "sealed", "independent_evaluation")):
            accessed = True
        elif any(marker in normalized for marker in ("development", "regression", "public", "smoke")):
            accessed = False
        else:
            accessed = None
    return {
        "partition": partition.strip(),
        "evaluation_role": declared_role or "inferred",
        "held_out_evaluation_accessed": accessed,
    }

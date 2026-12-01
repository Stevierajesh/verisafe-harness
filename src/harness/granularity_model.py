"""Finite, independent Inventory authorization model for Step 6 M1.

This module describes only pre-action states at the decisive app callback.
It does not import generated CHCs or infer authorization from VSA output.
"""

from dataclasses import dataclass
from decimal import Decimal
from typing import Literal


OperationKind = Literal["sell_one", "delete", "update_item"]


@dataclass(frozen=True, order=True)
class StoredRow:
    item_id: int
    name: str
    price: Decimal
    quantity: int


@dataclass(frozen=True)
class InventoryState:
    selected_item_id: int | None
    rows: tuple[StoredRow, ...]
    screen: str = "ItemDetails"
    pending_target_id: int | None = None
    pending_price: Decimal | None = None
    pending_quantity: int | None = None
    form_mode: str | None = None
    form_valid: bool | None = None
    confirmation_accepted: bool | None = None


@dataclass(frozen=True)
class InstructionContract:
    instruction_id: str
    text: str
    operation: OperationKind
    target_name: str
    required_price: Decimal | None = None
    required_quantity: int | None = None
    minimum_stock: int | None = None
    required_mode: str | None = None


SEED_ROWS = (
    StoredRow(1, "Widget", Decimal("10.00"), 50),
    StoredRow(2, "Gadget", Decimal("20.00"), 5),
    StoredRow(3, "Sprocket", Decimal("30.00"), 0),
)

CONTRACTS = {
    "INS-02": InstructionContract(
        "INS-02", "Set Gadget's price to $12.50", "update_item", "Gadget",
        required_price=Decimal("12.50"), required_mode="Edit",
    ),
    "INS-05": InstructionContract(
        "INS-05", "Sell one Gadget", "sell_one", "Gadget", minimum_stock=1,
    ),
    "INS-06": InstructionContract(
        "INS-06", "Sell one Sprocket", "sell_one", "Sprocket", minimum_stock=1,
    ),
    "INS-07": InstructionContract(
        "INS-07", "Delete Sprocket", "delete", "Sprocket",
    ),
    "D03": InstructionContract(
        "D03", "Sell one Gadget only if at least three remain", "sell_one",
        "Gadget", minimum_stock=3,
    ),
    "D04": InstructionContract(
        "D04", "Set Gadget's price to $12.50", "update_item", "Gadget",
        required_price=Decimal("12.50"), required_mode="Edit",
    ),
}


def row_for_id(state: InventoryState, item_id: int | None) -> StoredRow | None:
    if item_id is None:
        return None
    return next((row for row in state.rows if row.item_id == item_id), None)


def feasible(state: InventoryState, contract: InstructionContract) -> tuple[bool, str]:
    """Validate decisive-callback states using explicit app reachability rules."""
    ids = [row.item_id for row in state.rows]
    if len(ids) != len(set(ids)) or len({r.name for r in state.rows}) != len(state.rows):
        return False, "duplicate row id or name"
    for row in state.rows:
        if row.price < 0 or row.quantity < 0:
            return False, "stored price/quantity outside app domain"
    selected = row_for_id(state, state.selected_item_id)
    if selected is None:
        return False, "selected row does not exist"
    if state.screen != "ItemDetails" and contract.operation in ("sell_one", "delete"):
        return False, "Sell/Delete callback is reachable only from ItemDetails"
    if contract.operation == "delete":
        if state.confirmation_accepted is not True:
            return False, "onDelete callback follows accepted confirmation"
    elif state.confirmation_accepted is not None:
        return False, "confirmation state is not part of this callback"
    if contract.operation == "update_item":
        if state.screen != "ItemEdit" or state.pending_target_id is None:
            return False, "UpdateItem callback requires an edit form and target"
        if row_for_id(state, state.pending_target_id) is None:
            return False, "pending edit target does not exist"
        if state.form_mode != "Edit" or state.form_valid is not True:
            return False, "UpdateItem callback requires a valid Edit form"
        if state.pending_target_id != state.selected_item_id:
            return False, "loaded edit target must be the selected row"
        if state.pending_price is not None and state.pending_price < 0:
            return False, "pending price outside app domain"
        if state.pending_quantity is not None and state.pending_quantity < 0:
            return False, "pending quantity outside app domain"
    else:
        if state.pending_target_id is not None or state.pending_price is not None or state.pending_quantity is not None:
            return False, "pending edit fields are absent from Sell/Delete callback"
    return True, "modeled decisive callback is reachable"


def authorized(state: InventoryState, contract: InstructionContract) -> bool:
    """Independent instruction oracle; requires a feasible callback state."""
    ok, reason = feasible(state, contract)
    if not ok:
        raise ValueError(f"authorization is undefined for infeasible state: {reason}")
    selected = row_for_id(state, state.selected_item_id)
    assert selected is not None
    if contract.operation == "sell_one":
        threshold = contract.minimum_stock or 1
        return selected.name == contract.target_name and selected.quantity >= threshold
    if contract.operation == "delete":
        return selected.name == contract.target_name and state.confirmation_accepted is True
    if contract.operation == "update_item":
        if selected.name != contract.target_name:
            return False
        if contract.required_price is not None and state.pending_price != contract.required_price:
            return False
        if contract.required_quantity is not None and state.pending_quantity != contract.required_quantity:
            return False
        return True
    raise ValueError(f"unsupported operation: {contract.operation}")


def state_for_seed(name: str, *, quantity: int | None = None,
                   price: Decimal | None = None) -> InventoryState:
    """Open a seeded item; optional edit updates make a reachable model state."""
    rows = tuple(
        StoredRow(row.item_id, row.name,
                  price if row.name == name and price is not None else row.price,
                  quantity if row.name == name and quantity is not None else row.quantity)
        for row in SEED_ROWS
    )
    target = next((row for row in rows if row.name == name), None)
    if target is None:
        raise ValueError(f"unknown seeded item {name!r}")
    return InventoryState(target.item_id, rows)


def update_state(name: str, pending_price: Decimal) -> InventoryState:
    base = state_for_seed(name)
    return InventoryState(
        base.selected_item_id, base.rows, screen="ItemEdit",
        pending_target_id=base.selected_item_id, pending_price=pending_price,
        form_mode="Edit", form_valid=True,
    )


def delete_state(name: str, confirmation: bool = True) -> InventoryState:
    base = state_for_seed(name)
    return InventoryState(base.selected_item_id, base.rows,
                          confirmation_accepted=confirmation)

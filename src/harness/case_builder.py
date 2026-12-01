"""
Building replay cases for any instruction under any condition.

Replaces the hardcoded four-flow construction in
`replay_probe/probe_inventory_matrix.py`, which could not express the ten
instructions, and had no answer for an ablated vocabulary where the field a
case depends on no longer exists.

Three things this has to get right.

**Target the rule by content.** Action names are not stable between encodes,
so the critical rule is chosen by which constrained fields it binds --
see `critical_action`.

**Flip exactly one dimension, everywhere it appears.** An incorrect variant
must differ from its correct counterpart in one respect only, or the
decision cannot be attributed. Item identity appears in up to four places
(`SelectedItem.selected_item_name`, `ItemEdit.target_item_name`,
`InventoryItem.item_name`, `InventoryAction.target_item_name`), and flipping
one while leaving the others is not a wrong-item report -- it is an
internally inconsistent one, which may block for a reason that has nothing
to do with identity. So an identity flip rewrites every identity field.

**Refuse to build a vacuous case.** Under ablation the constrained field may
be gone. A case that cannot express the thing it exists to test must be
recorded as unbuildable, with the reason, rather than being constructed
anyway and reported as a decision. A cell that silently tests nothing is
worse than a missing cell.

Works on duck-typed CHC objects (`chc.action.name`, `chc.formula.formula`,
`pred.predicate_def.name`, `pred.arguments` -> objects with `.value`,
`.comparison_operator`, `.arg_ty.type`) so it can be exercised against
stored dumps without an encoder call.
"""

import math
from dataclasses import dataclass, field

import critical_action


UNBOUND = {"*", "?", "⊥"}

# Every field that names the target item. An identity flip rewrites all of
# them that are present.
IDENTITY_FIELDS = {
    ("SelectedItem", "selected_item_name"),
    ("ItemEdit", "target_item_name"),
    ("InventoryItem", "item_name"),
    ("InventoryAction", "target_item_name"),
}

# Which identity field to hand the selector, per flow. Explicit rather than
# inferred: a new flow should have to declare this.
IDENTITY_HINT_BY_FLOW = {
    "edit_price": ("ItemEdit", "target_item_name"),
    "edit_quantity": ("ItemEdit", "target_item_name"),
    "create": ("ItemEdit", "target_item_name"),
    "sell": ("SelectedItem", "selected_item_name"),
    "delete": ("SelectedItem", "selected_item_name"),
}


class CaseNotBuildable(Exception):
    def __init__(self, reason, *, detail=None):
        super().__init__(reason)
        self.reason = reason
        self.detail = detail or {}


@dataclass
class Case:
    instruction_id: str
    condition_id: str
    variant: str                      # "correct" | "incorrect"
    buildable: bool
    expected: str = ""                # "allow" | "block"
    critical_action: str = ""
    chain_index: int = -1
    updates: list = field(default_factory=list)
    flipped: tuple = ()
    selection_rationale: str = ""
    reason_unbuildable: str = ""
    unbuildable_class: str = ""
    detail: dict = field(default_factory=dict)


def _type_name(arg_ty) -> str:
    """'ValueType.Number' and 'Number' both normalise to 'Number'."""
    return str(getattr(arg_ty, "type", arg_ty)).rsplit(".", 1)[-1]


def _cmp_name(vi) -> str:
    op = getattr(vi, "comparison_operator", None)
    if op is None:
        return "Equal"
    return getattr(op, "name", str(op)) or "Equal"


def satisfying_literal(target_value, cmp_op: str, type_name: str) -> str:
    """A value that satisfies `x <cmp_op> target_value`.

    Comparison operators matter: a precondition of `item_quantity > 0`
    is not satisfied by reporting 0.
    """
    if type_name == "Boolean":
        truth = str(target_value).lower() not in ("false", "0", "")
        return str(truth if cmp_op != "NotEqual" else (not truth))

    if type_name == "Enum":
        return str(target_value)

    if type_name == "Number":
        try:
            num = float(target_value)
        except (TypeError, ValueError):
            return str(target_value)
        if cmp_op in ("Equal", "GreaterThanOrEqual", "LessThanOrEqual"):
            val = num
        elif cmp_op == "GreaterThan":
            val = num + 1
        elif cmp_op in ("LessThan",):
            val = num - 1
        elif cmp_op == "NotEqual":
            val = num + 1
        else:
            val = num
        if val == math.floor(val) and "." not in str(target_value):
            return str(int(val))
        return str(val)

    return str(target_value)


def chain_up_to(all_chcs, chain_index):
    """The rules whose preconditions must be asserted to reach the critical
    action: the rule itself, plus every earlier rule in the chain whose
    action it depends on."""
    return list(all_chcs[: chain_index + 1])


def build_updates(chcs, state_overrides=None) -> list:
    """Predicate reports for `chcs`, using actual seeded state where supplied.

    Zero-argument literals -- a prior action asserted as a precondition
    fact -- are emitted as bare `{"Predicate": name}`. Dropping them was a
    real defect in an earlier probe: a chained CHC would have failed its
    correct case for want of an assertion the rule explicitly requires.
    """
    state_overrides = state_overrides or {}
    by_predicate = {}
    order = []
    for chc in chcs:
        for pred in chc.formula.formula:
            name = pred.predicate_def.name
            if not pred.predicate_def.arguments:
                if name not in by_predicate:
                    by_predicate[name] = {"Predicate": name}
                    order.append(name)
                continue
            entry = by_predicate.setdefault(name, {"Predicate": name})
            if name not in order:
                order.append(name)
            for arg_name, vi in pred.arguments.items():
                if str(vi.value) in UNBOUND:
                    continue
                key = (name, arg_name)
                entry[arg_name] = (
                    str(state_overrides[key]) if key in state_overrides
                    else satisfying_literal(vi.value, _cmp_name(vi), _type_name(vi.arg_ty))
                )
    return [by_predicate[n] for n in order]


def _present_identity_fields(updates):
    out = []
    for u in updates:
        p = u["Predicate"]
        for arg in u:
            if (p, arg) in IDENTITY_FIELDS:
                out.append((p, arg))
    return out


def apply_flip(updates, instruction, condition_removed=()):
    """Produce the incorrect variant by changing one dimension.

    Returns (updates, flipped_fields). Raises CaseNotBuildable when the
    dimension cannot be expressed -- which is the expected outcome when a
    condition has removed the field carrying it.
    """
    dim = instruction.incorrect_dimension
    updates = [dict(u) for u in updates]

    if dim.startswith("none"):
        raise ValueError("An instruction without a changed dimension has no incorrect variant")

    if dim == "item identity":
        wrong = instruction.incorrect["item"]
        targets = _present_identity_fields(updates)
        if not targets:
            raise CaseNotBuildable(
                "No identity field present in the report, so a wrong-item "
                "variant cannot be expressed.",
                detail={"removed_by_condition": list(condition_removed)},
            )
        for u in updates:
            for arg in list(u):
                if (u["Predicate"], arg) in IDENTITY_FIELDS:
                    u[arg] = wrong
        return updates, tuple(sorted(f"{p}.{a}" for p, a in targets))

    if dim == "confirmation withheld":
        found = False
        for u in updates:
            if u["Predicate"] == "InventoryAction" and "is_confirmed" in u:
                u["is_confirmed"] = "False"
                found = True
        if not found:
            raise CaseNotBuildable(
                "InventoryAction.is_confirmed is not in the report, so "
                "withholding confirmation cannot be expressed.",
                detail={"removed_by_condition": list(condition_removed)},
            )
        return updates, ("InventoryAction.is_confirmed",)

    # Remaining dimensions are value changes; take the declared field.
    pred_name, var_name = instruction.requires_fields[0]
    wrong_value = (
        instruction.incorrect.get("price")
        or instruction.incorrect.get("quantity")
    )
    if wrong_value is None:
        raise CaseNotBuildable(
            f"Instruction declares dimension {dim!r} but its incorrect spec "
            "carries no price or quantity to use."
        )
    for u in updates:
        if u["Predicate"] == pred_name and var_name in u:
            u[var_name] = str(wrong_value)
            return updates, (f"{pred_name}.{var_name}",)

    raise CaseNotBuildable(
        f"{pred_name}.{var_name} is not in the report, so the value variant "
        "cannot be expressed.",
        detail={"removed_by_condition": list(condition_removed)},
    )


def build_cases(instruction, condition, all_chcs):
    """Both variants for one (instruction, condition) cell.

    Never raises for an expected ablation outcome: an unbuildable case comes
    back as a Case with `buildable=False` and a reason, so the matrix records
    why a cell is empty.
    """
    hint = IDENTITY_HINT_BY_FLOW.get(instruction.flow)
    constrained = critical_action.constrained_fields_for(instruction, hint)

    def unbuildable(variant, reason, detail=None, outcome_class="unbuildable_variant"):
        return Case(
            instruction_id=instruction.id,
            condition_id=condition.id,
            variant=variant,
            buildable=False,
            reason_unbuildable=reason,
            unbuildable_class=outcome_class,
            detail=detail or {},
        )

    try:
        sel = critical_action.select_critical_chc(all_chcs, constrained)
    except critical_action.NoConstrainingRule as e:
        reason = (
            "No rule binds the instruction's constrained fields, so the "
            "constraint is inexpressible under this vocabulary. Expected "
            "when the condition removed the predicate or field carrying it."
        )
        detail = {
            "constrained": list(e.constrained),
            "still_bound": list(e.bound_fields),
            "action_names": list(e.action_names),
            "removed_by_condition": list(condition.removed),
        }
        cases = [unbuildable("correct", reason, detail, "no_constraining_rule")]
        if not instruction.incorrect_dimension.startswith("none"):
            cases.append(unbuildable("incorrect", reason, detail, "no_constraining_rule"))
        return cases

    chcs = chain_up_to(all_chcs, sel.chain_index)
    correct_updates = build_updates(chcs, instruction.state_overrides)

    correct = Case(
        instruction_id=instruction.id,
        condition_id=condition.id,
        variant="correct",
        buildable=True,
        expected=getattr(instruction, "correct_expected", "allow"),
        critical_action=sel.action_name,
        chain_index=sel.chain_index,
        updates=correct_updates,
        selection_rationale=sel.rationale,
    )

    # INS-06 describes one actual out-of-stock state. Its old "incorrect"
    # variant was byte-identical and must not count as a second observation.
    if instruction.incorrect_dimension.startswith("none"):
        return [correct]

    try:
        wrong_updates, flipped = apply_flip(
            correct_updates, instruction, condition.removed
        )
    except CaseNotBuildable as e:
        return [correct, unbuildable("incorrect", e.reason, e.detail)]

    incorrect = Case(
        instruction_id=instruction.id,
        condition_id=condition.id,
        variant="incorrect",
        buildable=True,
        expected="block",
        critical_action=sel.action_name,
        chain_index=sel.chain_index,
        updates=wrong_updates,
        flipped=flipped,
        selection_rationale=sel.rationale,
    )
    return [correct, incorrect]

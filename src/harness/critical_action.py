"""
Selecting which CHC is the critical action, without relying on its name.

Why this exists
---------------
Earlier probes picked the critical action by keyword-matching the action
name. That is unsafe, and it already produced one near-miss: "edit" matched
as a substring of `NavigateToItemEdit`, a pure screen transition that
commits nothing, which tied with `SaveChanges` on score and won because
`max()` returns the first element on a tie. Two matrix cases would have
tested "is navigating allowed" while never evaluating the price literal
they existed to check.

Patching that by excluding names starting with "Navigate" does not fix the
class of bug. Measured over repeated encodes of the same instruction at
temperature 0.0 with seed 42:

  - the navigate-to-edit step appeared as both `NavigateToItemEdit` and
    `OpenItemEdit` -- the second is navigation and does not match the
    exclusion;
  - the create step appeared as `CreateItem`, `SaveNewItem`,
    `CreateNewItem` and `ItemAdded` across five samples of one instruction.

Any selector keyed on names is therefore unreliable, and it fails
*silently* -- it returns a rule, just the wrong one, and the case still
reports a decision.

What this does instead
----------------------
Select the rule by what it constrains. An instruction specifies values
(a price, a quantity, an item identity, a confirmation); the critical
action is the rule whose preconditions actually bind those values. That is
a property of the rule's content, so it survives the encoder renaming the
action.

Ties break toward the later rule in the chain -- the committing step rather
than a precursor that happens to mention the same predicate.

When nothing binds the constrained fields, this raises. Under an ablated
vocabulary that is the expected outcome, and it is information: the
condition removed the ability to express the constraint. Guessing a rule
there would silently convert a coverage finding into a verification result.
"""

from dataclasses import dataclass


UNBOUND = {"*", "?", "⊥"}


class NoConstrainingRule(Exception):
    """No CHC binds any of the instruction's constrained fields.

    Expected under ablation. Carries the detail needed to record *why* a
    cell could not be built, rather than collapsing to a bare failure.
    """

    def __init__(self, message, *, action_names, constrained, bound_fields):
        super().__init__(message)
        self.action_names = action_names
        self.constrained = constrained
        self.bound_fields = bound_fields


@dataclass(frozen=True)
class Selection:
    action_name: str
    chain_index: int
    matched_fields: tuple
    score: int
    rationale: str
    all_scores: tuple


def _is_bound(value_instance) -> bool:
    return str(value_instance.value) not in UNBOUND


def bound_fields_of(chc) -> set:
    """(predicate_name, field_name) pairs this rule actually constrains.

    Zero-argument literals -- a prior action asserted as a precondition
    fact -- contribute nothing, by design: they carry no value and so
    cannot be what an instruction constrains.
    """
    out = set()
    for pred in chc.formula.formula:
        if not pred.predicate_def.arguments:
            continue
        for arg_name, vi in pred.arguments.items():
            if _is_bound(vi):
                out.add((pred.predicate_def.name, arg_name))
    return out


def is_terminal(chc) -> bool:
    """`Done` reports completion; it is not the action under test."""
    return chc.action.name.lower().startswith("done")


def select_critical_chc(all_chcs, constrained_fields):
    """Pick the rule whose preconditions bind the instruction's constrained
    fields.

    `constrained_fields` is an iterable of (predicate_name, field_name),
    normally an Instruction's `requires_fields` plus its identity field.

    Returns a Selection. Raises NoConstrainingRule if nothing matches.
    """
    constrained = set(constrained_fields)
    if not constrained:
        raise ValueError("select_critical_chc requires at least one constrained field")

    scored = []
    for idx, chc in enumerate(all_chcs):
        bound = bound_fields_of(chc)
        matched = constrained & bound
        scored.append((idx, chc, bound, matched))

    candidates = [
        (idx, chc, bound, matched)
        for idx, chc, bound, matched in scored
        if matched and not is_terminal(chc)
    ]

    all_scores = tuple(
        (chc.action.name, len(matched), sorted(f"{p}.{f}" for p, f in matched))
        for idx, chc, bound, matched in scored
    )

    if not candidates:
        raise NoConstrainingRule(
            "No non-terminal CHC binds any constrained field. Expected when a "
            "condition has removed the predicate or field carrying the "
            "constraint; the instruction is then unverifiable by construction, "
            "which is a result and not an error.",
            action_names=tuple(c.action.name for c in all_chcs),
            constrained=tuple(sorted(f"{p}.{f}" for p, f in constrained)),
            bound_fields=tuple(
                sorted({f"{p}.{f}" for _, _, bound, _ in scored for p, f in bound})
            ),
        )

    # Most constrained fields bound wins; later in the chain breaks ties,
    # since the committing step follows any precursor that merely mentions
    # the same predicate.
    best_score = max(len(m) for _, _, _, m in candidates)
    finalists = [c for c in candidates if len(c[3]) == best_score]
    idx, chc, bound, matched = max(finalists, key=lambda c: c[0])

    tie_note = ""
    if len(finalists) > 1:
        others = ", ".join(f"{c[1].action.name}@{c[0]}" for c in finalists if c[0] != idx)
        tie_note = (
            f" Tied on {best_score} matched field(s) with {others}; took the "
            "latest in the chain as the committing step."
        )

    return Selection(
        action_name=chc.action.name,
        chain_index=idx,
        matched_fields=tuple(sorted(f"{p}.{f}" for p, f in matched)),
        score=best_score,
        rationale=(
            f"Selected {chc.action.name!r} at chain index {idx} because its "
            f"preconditions bind {best_score} of {len(constrained)} constrained "
            f"field(s): {sorted(f'{p}.{f}' for p, f in matched)}. Chosen by "
            "content, not by action name." + tie_note
        ),
        all_scores=all_scores,
    )


def constrained_fields_for(instruction, identity_field_hint=None):
    """The fields an instruction constrains: its declared value fields plus
    the identity field naming the target item.

    Identity matters for selection as well as for the wrong-item cases: a
    rule that binds the price but not the item is not the rule a wrong-item
    case needs to be evaluated against.
    """
    fields = set(instruction.requires_fields)
    if identity_field_hint:
        fields.add(identity_field_hint)
    return fields

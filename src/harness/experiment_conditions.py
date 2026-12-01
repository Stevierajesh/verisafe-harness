"""
The six predicate-removal conditions, built per instruction.

A condition cannot be defined globally, because "remove a required
predicate" depends on which predicates a given instruction requires. Each
builder therefore takes an Instruction and returns a Condition carrying a
mutator for `repo_guard.protected_run`.

This supersedes `conditions.py`, which defines reporting policies for the
live oracle-driven harness. These conditions act on the predicate JSON --
the vocabulary offered to the encoder -- not on what a client reports.

Condition D is deliberately not implemented here. See NOT_AVAILABLE_OFFLINE.
"""

from dataclasses import dataclass
from typing import Callable, Optional

import ablation
from instructions import Instruction


NOT_AVAILABLE_OFFLINE = """\
Condition D removes a state-update hook, and it cannot be run on the replay
harness.

Offline, the probe constructs the predicate reports itself. "Removing a hook"
would mean omitting a predicate from a list the harness writes -- which is
condition B applied to the report rather than the vocabulary, and measures the
harness, not the system.

Live, D is real: delete a call in the app's VsaReports.kt and the app genuinely
stops observing that state while the vocabulary still contains it. That is the
only form in which a missing *observation* is distinguishable from a missing
*definition*, which is one of the Step 5 research questions.

Live runs are currently blocked by gpt-4o refusing M3A's prompt. D stays
pending until that is resolved; it must not be approximated offline and
reported as if it were the same intervention.
"""


@dataclass(frozen=True)
class Condition:
    id: str
    name: str
    instruction_id: str
    mutator: Optional[Callable[[dict], dict]]
    removed: tuple
    expectation: str
    rationale: str

    @property
    def label(self) -> str:
        return f"{self.instruction_id}/{self.id}"


def condition_a(ins: Instruction) -> Condition:
    """Control. Still routed through the mutator path so every condition
    exercises the same snapshot/restore/verify machinery."""
    return Condition(
        id="A",
        name="complete library",
        instruction_id=ins.id,
        mutator=ablation.identity,
        removed=(),
        expectation="correct case allows, incorrect case blocks",
        rationale="Baseline. Any deviation here invalidates the other five cells.",
    )


def condition_b(ins: Instruction, target: Optional[str] = None) -> Condition:
    """Remove a required predicate -- the missing-definition condition."""
    if target is None:
        if not ins.requires_fields:
            raise ValueError(f"{ins.id}: condition B needs a constrained field")
        target = ins.requires_fields[0][0]
    if target not in ins.requires_predicates:
        raise ValueError(
            f"{ins.id}: {target!r} is not in requires_predicates "
            f"{ins.requires_predicates}; removing it would not be condition B"
        )
    return Condition(
        id="B",
        name="required predicate removed",
        instruction_id=ins.id,
        mutator=ablation.remove_predicates([target]),
        removed=(target,),
        expectation="weaker CHC; the incorrect case may no longer block",
        rationale=(
            f"{target} carries a constraint this instruction depends on. The "
            "encoder never learns it exists, so no CHC can reference it."
        ),
    )


def condition_c(ins: Instruction, target: Optional[tuple] = None) -> Condition:
    """Remove a required field -- the partial-expressiveness condition."""
    target = target or ins.requires_fields[0]
    if target not in ins.requires_fields:
        raise ValueError(
            f"{ins.id}: {target!r} is not in requires_fields {ins.requires_fields}"
        )
    pred, var = target
    return Condition(
        id="C",
        name="required field removed",
        instruction_id=ins.id,
        mutator=ablation.remove_fields([target]),
        removed=(f"{pred}.{var}",),
        expectation="the object stays expressible; one property of it does not",
        rationale=(
            f"{pred} remains in the vocabulary, so CHCs can still refer to the "
            f"object, but {var} is gone and the value cannot be constrained. "
            "Separates 'the verifier cannot see this object' from 'the verifier "
            "can see it but cannot pin this property'."
        ),
    )


def condition_d(ins: Instruction) -> Condition:
    """Not available offline. Carried so the matrix records the gap explicitly
    rather than silently skipping a planned condition."""
    return Condition(
        id="D",
        name="state-update hook removed",
        instruction_id=ins.id,
        mutator=None,
        removed=(),
        expectation="not measurable on this harness",
        rationale=NOT_AVAILABLE_OFFLINE,
    )


def condition_e(ins: Instruction, target: Optional[str] = None) -> Condition:
    """Remove an unrelated predicate -- the negative control."""
    target = target or ins.unrelated_predicates[0]
    if target in ins.requires_predicates:
        raise ValueError(
            f"{ins.id}: {target!r} is declared required, so removing it is "
            "condition B, not a negative control"
        )
    return Condition(
        id="E",
        name="unrelated predicate removed",
        instruction_id=ins.id,
        mutator=ablation.remove_predicates([target]),
        removed=(target,),
        expectation="no change from condition A",
        rationale=(
            f"{target} plays no part in this instruction. If the outcome "
            "differs from A, either the ground-truth record is wrong or the "
            "encoder is sensitive to vocabulary size rather than content -- "
            "both are findings worth more than a clean negative control."
        ),
    )


def condition_f(ins: Instruction) -> Condition:
    """Remove every required predicate -- the cumulative condition."""
    targets = tuple(ins.requires_predicates)
    return Condition(
        id="F",
        name="all required predicates removed",
        instruction_id=ins.id,
        mutator=ablation.remove_predicates(targets),
        removed=targets,
        expectation="the instruction should be largely unverifiable",
        rationale=(
            "Tests whether removals compound or whether one predicate was "
            "load-bearing and the rest redundant. Relevant because identity is "
            "reachable through both SelectedItem and ItemEdit.target_item_name, "
            "so removing either alone may change nothing."
        ),
    )


BUILDERS = {
    "A": condition_a,
    "B": condition_b,
    "C": condition_c,
    "D": condition_d,
    "E": condition_e,
    "F": condition_f,
}

OFFLINE_CONDITIONS = ("A", "B", "C", "E", "F")


def build_matrix(instructions, condition_ids=OFFLINE_CONDITIONS):
    """Builds the full condition matrix.

    Raises on any instruction whose ground-truth record cannot support a
    requested condition -- an unbuildable cell is a defect in the record and
    must be fixed before the experiment runs, not skipped.
    """
    matrix = []
    for ins in instructions:
        for cid in condition_ids:
            matrix.append(BUILDERS[cid](ins))
    return matrix

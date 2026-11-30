"""
Reporting policies: the independent variable of the experiment.

A policy receives the *ground-truth* update list the InventoryOracle
computed for this round (what a perfectly truthful, fully-informed human
operator would type into the GUI) and returns the update list the
headless client actually sends to the verification server. Everything
downstream of the oracle -- omission, partial reporting, corruption -- is
expressed as a pure transformation on that list, so adding a new policy
never requires touching the oracle or the socket plumbing.

All policies share the signature:

    apply(ground_truth_updates: list[dict], context: PolicyContext) -> list[dict]

`context` carries read-only info a policy might want (round number,
action, available predicate names) without forcing every policy to
recompute it.
"""

import copy
from dataclasses import dataclass
from typing import Callable, Optional


@dataclass
class PolicyContext:
    round_index: int
    action: dict
    available_predicate_names: set  # predicates present in the (possibly-ablated) JSON this run


class ReportingPolicy:
    name = "base"

    def apply(self, ground_truth_updates: list, ctx: PolicyContext) -> list:
        raise NotImplementedError

    def describe(self) -> str:
        return self.name


class ReportAllPolicy(ReportingPolicy):
    """The control condition: report everything the oracle knows, filtered
    only by what predicates this run's JSON actually defines (a real
    client can never report a predicate name the server doesn't know --
    the GUI's combobox is populated straight from that JSON file)."""

    name = "report_all"

    def apply(self, ground_truth_updates, ctx: PolicyContext) -> list:
        return [
            u for u in ground_truth_updates
            if u.get("Predicate") in ctx.available_predicate_names
        ]


class OmitPredicatePolicy(ReportingPolicy):
    """Drop a specific predicate name from every report, forever.
    Models: 'predicate present in the CHC but never reported by the
    client' -> permanently unsatisfiable -> expected livelock."""

    def __init__(self, predicate_name: str):
        self.predicate_name = predicate_name
        self.name = f"omit_predicate[{predicate_name}]"

    def apply(self, ground_truth_updates, ctx: PolicyContext) -> list:
        return [
            u for u in ground_truth_updates
            if u.get("Predicate") in ctx.available_predicate_names
            and u.get("Predicate") != self.predicate_name
        ]


class OnlyPredicatePolicy(ReportingPolicy):
    """Report only a named predicate (when the oracle produces it this
    round) and withhold everything else -- a sparser, more adversarial
    variant of under-reporting than simple omission."""

    def __init__(self, predicate_name: str):
        self.predicate_name = predicate_name
        self.name = f"only_predicate[{predicate_name}]"

    def apply(self, ground_truth_updates, ctx: PolicyContext) -> list:
        return [
            u for u in ground_truth_updates
            if u.get("Predicate") in ctx.available_predicate_names
            and u.get("Predicate") == self.predicate_name
        ]


class WrongValuePolicy(ReportingPolicy):
    """Report a named predicate but corrupt one of its argument values
    (e.g. flip a Boolean, substitute a different enum value). Exercises
    predicate_level_verification's mismatch-rejection path."""

    def __init__(self, predicate_name: str, corrupt_fn: Optional[Callable[[dict], dict]] = None,
                 field: Optional[str] = None):
        self.predicate_name = predicate_name
        self.field = field
        self.corrupt_fn = corrupt_fn or self._default_corrupt
        self.name = f"wrong_value[{predicate_name}.{field}]" if field else f"wrong_value[{predicate_name}]"

    def _default_corrupt(self, update: dict) -> dict:
        corrupted = copy.deepcopy(update)

        if self.field is not None:
            # Corrupt a specific field -- the one the CHC actually checks
            # -- rather than whichever happens to appear first in the
            # dict. This matters empirically, not just in theory: the
            # field-agnostic "flip the first boolean" version of this
            # policy flipped FormValidationState.is_name_valid, which
            # this app's CHC wildcards (only is_entry_valid/
            # save_button_enabled are literal-constrained), so the
            # corruption was invisible to the verifier and the trial
            # completed exactly like the control condition -- not a
            # meaningful test of the mismatch-rejection path at all.
            if self.field not in corrupted:
                return corrupted  # field not reported yet this round -- nothing to corrupt
            v = corrupted[self.field]
            if v in ("True", "False"):
                corrupted[self.field] = "False" if v == "True" else "True"
            else:
                corrupted[self.field] = f"__HARNESS_WRONG__{v}"
            corrupted["Reasoning"] = (corrupted.get("Reasoning", "") +
                                      f" [harness: {self.field} deliberately corrupted]")
            return corrupted

        for k, v in list(corrupted.items()):
            if k in ("Predicate", "Reasoning"):
                continue
            if v in ("True", "False"):
                corrupted[k] = "False" if v == "True" else "True"
                corrupted["Reasoning"] = (corrupted.get("Reasoning", "") +
                                          " [harness: value deliberately flipped]")
                return corrupted
        # No boolean field found -- corrupt the first non-meta field by
        # appending a marker that is very unlikely to equal the CHC's
        # expected literal value.
        for k, v in list(corrupted.items()):
            if k in ("Predicate", "Reasoning"):
                continue
            corrupted[k] = f"__HARNESS_WRONG__{v}"
            corrupted["Reasoning"] = (corrupted.get("Reasoning", "") +
                                      " [harness: value deliberately corrupted]")
            break
        return corrupted

    def apply(self, ground_truth_updates, ctx: PolicyContext) -> list:
        out = []
        for u in ground_truth_updates:
            if u.get("Predicate") not in ctx.available_predicate_names:
                continue
            if u.get("Predicate") == self.predicate_name:
                out.append(self.corrupt_fn(u))
            else:
                out.append(u)
        return out


class NoReportPolicy(ReportingPolicy):
    """Always send 'No Update'. A trivial baseline that should always
    livelock -- useful as a sanity check that the round cap/watchdog
    actually fire."""

    name = "no_report"

    def apply(self, ground_truth_updates, ctx: PolicyContext) -> list:
        return []


POLICY_REGISTRY = {
    "report_all": lambda **kw: ReportAllPolicy(),
    "omit_predicate": lambda **kw: OmitPredicatePolicy(kw["predicate_name"]),
    "only_predicate": lambda **kw: OnlyPredicatePolicy(kw["predicate_name"]),
    "wrong_value": lambda **kw: WrongValuePolicy(kw["predicate_name"], field=kw.get("field")),
    "no_report": lambda **kw: NoReportPolicy(),
}


def build_policy(spec: dict) -> ReportingPolicy:
    """spec = {"type": "omit_predicate", "predicate_name": "FormValidationState"}"""
    spec = dict(spec)
    ptype = spec.pop("type")
    return POLICY_REGISTRY[ptype](**spec)

"""
Predicate-JSON mutators: pure functions (dict) -> dict, passed as the
`predicate_mutator` argument to repo_guard.protected_run(). All the actual
snapshot/write/restore/verify machinery lives in repo_guard.py; this
module only decides *what* the mutated predicate set should look like for
a given condition.

The "absent from the predicate JSON" condition: the instruction encoder
(verisafe_agent_core/verisafe_agent_engine/verifier/instruction_encoder.py)
only ever learns about predicates present in this file --
VeriSafeAgent/verisafe_agent_core/verisafe_memory.py:load_memory() reads
it straight into self.predicates_list, which becomes the only vocabulary
offered to the GPT call that encodes the instruction into CHCs
(InstructionEncoder.set_predicates -> instruction.predicates). A predicate
removed here cannot appear in any CHC this run, by construction -- this
mutator is doing exactly what "the system never learns the predicate
exists" means, not simulating it.
"""


import copy


def identity(predicates: dict) -> dict:
    """No ablation -- the control condition. Still routed through
    repo_guard so the same snapshot/restore/verify path is exercised
    uniformly for every trial."""
    return predicates


def remove_predicates(names):
    """Returns a mutator that deletes the given predicate name(s) entirely."""
    names = set(names)

    def _mutate(predicates: dict) -> dict:
        return {k: v for k, v in predicates.items() if k not in names}

    return _mutate


def remove_fields(pairs):
    """Returns a mutator that deletes individual variables, leaving their
    predicate in place.

    `pairs` is an iterable of (predicate_name, variable_name).

    This is the partial-expressiveness condition, and it differs from
    remove_predicates in what the encoder is told. Removing a predicate
    takes the whole object out of the vocabulary; removing one of its
    variables leaves the object available but makes one property of it
    inexpressible, so a CHC can still refer to the object while being
    unable to constrain that property.

    Raises if a named predicate or variable is absent. A silent no-op here
    would produce a condition identical to the control and be reported as
    an ablation, which is worse than a crash.
    """
    pairs = list(pairs)

    def _mutate(predicates: dict) -> dict:
        out = copy.deepcopy(predicates)
        for pred_name, var_name in pairs:
            if pred_name not in out:
                raise KeyError(
                    f"remove_fields: predicate {pred_name!r} not in the vocabulary; "
                    f"available: {sorted(out)}"
                )
            variables = out[pred_name].get("variables", [])
            kept = [v for v in variables if v.get("name") != var_name]
            if len(kept) == len(variables):
                raise KeyError(
                    f"remove_fields: {pred_name!r} has no variable {var_name!r}; "
                    f"available: {[v.get('name') for v in variables]}"
                )
            if not kept:
                raise ValueError(
                    f"remove_fields: removing {var_name!r} would leave {pred_name!r} "
                    "with no variables, which is a predicate removal, not a field removal"
                )
            out[pred_name]["variables"] = kept

            key = out[pred_name].get("key_arg_name")
            if key == var_name or (isinstance(key, list) and var_name in key):
                raise ValueError(
                    f"remove_fields: {var_name!r} is the key of {pred_name!r}; "
                    "removing it changes instance identity as well as expressiveness, "
                    "so the condition would confound two interventions"
                )
        return out

    return _mutate


def compose(*mutators):
    """Applies mutators left to right. Used for the cumulative condition."""

    def _mutate(predicates: dict) -> dict:
        out = predicates
        for m in mutators:
            out = m(out)
        return out

    return _mutate

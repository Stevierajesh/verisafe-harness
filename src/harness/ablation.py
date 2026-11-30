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

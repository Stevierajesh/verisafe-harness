"""
Guarantees the VeriSafeAgent repo is byte-identical before and after every
trial, even though the *unmodified* system under test writes to a handful
of paths inside its own tree as an intrinsic side effect of running:

    dataset/predicates/com.example.inventory.json
        -- only touched when the harness deliberately ablates it.
    env/adb/0.png, env/adb/0.xml
        -- adbEnv.get_screenshot()/get_xml() (env/adb/adb_env.py) write
           here every round, at a hardcoded path relative to the
           process's cwd. curr_step is never incremented (the increment
           is commented out in adb_env.py), so this is always the same
           two files, repeatedly overwritten with the latest screen --
           not new files, but tracked ones whose *content* changes.
    verisafe_agent_core/verisafe_agent_engine/verifier/.cache/embedding_cache.pkl
        -- string_similarity.py resolves this relative to its own
           __file__, not cwd, so no amount of cwd/save_path juggling
           avoids it. It's a committed file in this repo (checked with
           `git log` against it) that grows as new strings get embedded.
    verisafe_agent_core/verisafe_agent_memory/com.example.inventory_experience.json
        -- would be written by VeriSafeMemory.save_experience(), but
           simulator.py hardcodes memory_save=False, so in practice this
           never fires. Guarded anyway in case that ever changes.

None of this is the harness "modifying the system under test" in the
sense the task cares about -- it's the system's own documented runtime
behavior, identical to what happens when a human runs the GUI by hand.
The obligation is narrower and sharper: whatever it touches, put back
exactly, and prove it with git rather than trusting our own bookkeeping.

Usage:

    with protected_run(predicate_mutator=lambda d: {...}) as available_predicates:
        ... launch simulator.py, run the trial ...

`predicate_mutator`, if given, receives the parsed predicate dict and
returns the dict to actually write to disk for the duration of the
`with` block (see ablation.py for the mutators used by each condition).
If omitted, the predicates file is left untouched.
"""

import hashlib
import json
import os
import subprocess
from contextlib import contextmanager
from typing import Callable, Optional

from . import config

MUTABLE_RELATIVE_PATHS = [
    "dataset/predicates/com.example.inventory.json",
    "env/adb/0.png",
    "env/adb/0.xml",
    "verisafe_agent_core/verisafe_agent_engine/verifier/.cache/embedding_cache.pkl",
    "verisafe_agent_core/verisafe_agent_memory/com.example.inventory_experience.json",
]


def _abs(rel: str) -> str:
    return os.path.join(config.VERISAFE_REPO, rel)


def _sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _git_status(repo: str) -> str:
    """Raw `git status --porcelain --ignored=matching` output, used as the
    ground-truth check that nothing in the tree changed. Sorted so line
    order can't cause a false mismatch."""
    try:
        out = subprocess.run(
            ["git", "status", "--porcelain", "--ignored=matching"],
            cwd=repo, capture_output=True, text=True, timeout=30, check=True,
        ).stdout
    except subprocess.CalledProcessError as e:
        raise RuntimeError(f"git status failed in {repo}: {e.stderr}") from e
    return "\n".join(sorted(out.splitlines()))


class RepoIntegrityError(RuntimeError):
    pass


def check_clean_before_batch():
    """Call once before running any trials. Raises if the repo isn't in
    the expected baseline state (should just be the pre-existing
    untracked .claude/.env/.venv entries) -- i.e. there's nothing from an
    earlier, improperly-torn-down run still sitting there."""
    status = _git_status(config.VERISAFE_REPO)
    unexpected = [
        line for line in status.splitlines()
        # Ignored entries ("!! ...") are not a dirty tree. Bytecode, adb
        # scratch files and the embedding cache used to be tracked upstream
        # and were gitignored precisely because every run rewrites them; they
        # are expected to be present and are not evidence of a bad teardown.
        if not line.startswith("!!")
        and not any(tag in line for tag in (".claude/", ".env", ".venv/"))
    ]
    if unexpected:
        raise RepoIntegrityError(
            "VeriSafeAgent repo is not in the expected clean baseline state "
            f"before starting trials. Unexpected git status lines:\n"
            + "\n".join(unexpected)
            + "\nResolve this (check `git status` / `git diff` in that repo) "
            "before running the harness."
        )


@contextmanager
def protected_run(predicate_mutator: Optional[Callable[[dict], dict]] = None):
    """See module docstring. Yields the set of predicate names visible to
    the system under test for the duration of the block."""
    repo = config.VERISAFE_REPO
    baseline_status = _git_status(repo)

    snapshots = {}  # rel_path -> (existed: bool, bytes|None)
    for rel in MUTABLE_RELATIVE_PATHS:
        abs_path = _abs(rel)
        if os.path.isfile(abs_path):
            with open(abs_path, "rb") as f:
                snapshots[rel] = (True, f.read())
        else:
            snapshots[rel] = (False, None)

    predicates_path = _abs("dataset/predicates/com.example.inventory.json")
    available_predicates = None

    try:
        if predicate_mutator is not None:
            existed, original_bytes = snapshots["dataset/predicates/com.example.inventory.json"]
            if not existed:
                raise RepoIntegrityError(f"{predicates_path} unexpectedly missing")
            data = json.loads(original_bytes.decode("utf-8"))
            mutated = predicate_mutator(data)
            with open(predicates_path, "w", encoding="utf-8") as f:
                json.dump(mutated, f, indent=4, ensure_ascii=False)
            available_predicates = set(mutated.keys())
        else:
            existed, original_bytes = snapshots["dataset/predicates/com.example.inventory.json"]
            available_predicates = set(json.loads(original_bytes.decode("utf-8")).keys())

        yield available_predicates

    finally:
        restore_errors = []
        for rel, (existed, original_bytes) in snapshots.items():
            abs_path = _abs(rel)
            try:
                if existed:
                    os.makedirs(os.path.dirname(abs_path), exist_ok=True)
                    with open(abs_path, "wb") as f:
                        f.write(original_bytes)
                else:
                    if os.path.isfile(abs_path):
                        os.remove(abs_path)
            except OSError as e:
                restore_errors.append(f"{rel}: {e}")

        if restore_errors:
            raise RepoIntegrityError(
                "Failed to restore one or more mutable files in the "
                "VeriSafeAgent repo:\n" + "\n".join(restore_errors)
            )

        # Re-verify every snapshotted file is byte-identical to what we
        # captured, independent of the git check below.
        mismatches = []
        for rel, (existed, original_bytes) in snapshots.items():
            abs_path = _abs(rel)
            if existed:
                with open(abs_path, "rb") as f:
                    now = f.read()
                if _sha256_bytes(now) != _sha256_bytes(original_bytes):
                    mismatches.append(rel)
            elif os.path.isfile(abs_path):
                mismatches.append(rel + " (should not exist but does)")
        if mismatches:
            raise RepoIntegrityError(
                "Byte-identity check failed after restore for: " + ", ".join(mismatches)
            )

        # Ground-truth check: ask git itself whether anything changed.
        final_status = _git_status(repo)
        if final_status != baseline_status:
            raise RepoIntegrityError(
                "git status differs from baseline after trial -- the repo "
                "was left in a different state than before this run.\n"
                f"BEFORE:\n{baseline_status}\nAFTER:\n{final_status}"
            )

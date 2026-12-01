"""
The predicate-removal matrix: every instruction under every condition.

10 instructions x 5 offline conditions x N repeats. Each cell gets its own
encode, because the condition mutates the predicate vocabulary *before*
encoding -- that is the intervention. Replaying one full-vocabulary encode
against every condition would measure nothing.

Repeats are mandatory, not optional. Five of the ten instructions produce
their declared predicate set less than every time (rates from 1/5 to 5/5 --
see the stability results), so a single encode per cell would leave cells
that silently tested nothing while still reporting a decision.

The runner compares verifier decisions with each instruction's declared
expected outcome. Cases without a constraining rule or a buildable report
stay outside that decision denominator. These ground-truth declarations
remain hypotheses for later independent review.

Usage:
    VSA_REPEATS=3 python run_matrix.py
    VSA_REPEATS=1 VSA_INSTRUCTIONS=INS-01,INS-02 python run_matrix.py   # smoke test
    VSA_CONDITIONS=B VSA_OUTPUT=matrix_b_repaired.json python run_matrix.py
    VSA_SELF_CORRECTIVE=1 VSA_OUTPUT=matrix_self_corrective.json python run_matrix.py
"""

import copy
from dataclasses import asdict
import os
import sys
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.abspath(os.path.join(HERE, ".."))
HARNESS = os.path.join(SRC, "harness")
# Both are needed: repo_guard imports config package-relatively
# (`from . import config`), while instructions/ablation/experiment_conditions
# import each other flat.
sys.path.insert(0, SRC)
sys.path.insert(0, HARNESS)

import config  # noqa: E402

VSA_ROOT = config.VERISAFE_REPO
sys.path.insert(0, VSA_ROOT)
os.chdir(VSA_ROOT)  # the predicate loader opens ./dataset/predicates/...

import instructions as instr_mod  # noqa: E402
import experiment_conditions as cond_mod  # noqa: E402
import case_builder as cb  # noqa: E402
from harness import repo_guard  # noqa: E402
from harness import matrix_reporting as reporting  # noqa: E402
from harness import fact_oracle, semantic_audit  # noqa: E402

from verisafe_agent_core.verisafe_agent import VeriSafeAgent  # noqa: E402
from verisafe_agent_core.verisafe_agent_engine.verifier.instruction_encoder import Config  # noqa: E402


OUT_DIR = HERE
REPEATS = int(os.environ.get("VSA_REPEATS", "3"))
ONLY = [s.strip() for s in os.environ.get("VSA_INSTRUCTIONS", "").split(",") if s.strip()]
ONLY_CONDITIONS = [
    s.strip() for s in os.environ.get("VSA_CONDITIONS", "").split(",") if s.strip()
]
OUTPUT_FILE = os.path.join(
    OUT_DIR, os.path.basename(os.environ.get("VSA_OUTPUT", "matrix_results.json"))
)
ENCODE_ATTEMPTS = 3
SELF_CORRECTIVE_SETTING = os.environ.get("VSA_SELF_CORRECTIVE", "0")
if SELF_CORRECTIVE_SETTING not in ("0", "1"):
    raise ValueError("VSA_SELF_CORRECTIVE must be 0 or 1")
SELF_CORRECTIVE = SELF_CORRECTIVE_SETTING == "1"
MEMORY_SAVE = False
MEMORY_LOAD = False
REQUEST_TIMEOUT_SECONDS = float(os.environ.get("VSA_REQUEST_TIMEOUT_SECONDS", "90"))
API_RETRIES = int(os.environ.get("VSA_API_RETRIES", "0"))


def redirect_embedding_cache():
    """string_similarity.py writes its cache via an atexit hook to a path that
    is tracked in the VeriSafeAgent repo. Redirect it so a run cannot dirty
    the system under test."""
    import string_similarity as ss

    safe_dir = os.path.join(OUT_DIR, ".embedding_cache")
    os.makedirs(safe_dir, exist_ok=True)
    safe_file = os.path.join(safe_dir, "embedding_cache.pkl")
    ss.cache_dir = safe_dir
    ss.cache_file = safe_file
    if os.path.exists(safe_file):
        try:
            import pickle

            with open(safe_file, "rb") as f:
                ss.cache = pickle.load(f)
        except Exception:
            ss.cache = {}
    return safe_file


def dump_chcs(agent):
    out = []
    for i, chc in enumerate(agent.chc_verifier.instruction_encoder.instruction.chcs):
        preconds = []
        for pred in chc.formula.formula:
            preconds.append(
                {
                    "predicate": pred.predicate_def.name,
                    "is_action": not bool(pred.predicate_def.arguments),
                    "args": {
                        k: {
                            "value": str(vi.value),
                            "cmp_op": (
                                vi.comparison_operator.name
                                if getattr(vi, "comparison_operator", None)
                                else None
                            ),
                            "type": str(vi.arg_ty.type).rsplit(".", 1)[-1],
                        }
                        for k, vi in pred.arguments.items()
                    },
                }
            )
        out.append(
            {"index": i, "action_name": chc.action.name, "preconditions": preconds}
        )
    return out


def state_predicates(chc_dump):
    names = set()
    for c in chc_dump:
        for p in c["preconditions"]:
            if not p["is_action"]:
                names.add(p["predicate"])
    return sorted(names)


class EncodeFailure(RuntimeError):
    def __init__(self, outcome_class, attempts, message):
        super().__init__(message)
        self.outcome_class = outcome_class
        self.attempts = attempts


def encode(instruction_text, save_path):
    """Encode with bounded retries, retaining every call and failed attempt.

    Returns (agent, chcs_dump, attempt_records). A zero-CHC result is never
    replayed: it remains a distinct harness outcome if all attempts fail.
    """
    attempts = []
    for number in range(1, ENCODE_ATTEMPTS + 1):
        agent = None
        start = time.perf_counter()
        try:
            agent = VeriSafeAgent(
                save_path=save_path,
                self_corrective=SELF_CORRECTIVE,
                memory_save=MEMORY_SAVE,
                memory_load=MEMORY_LOAD,
            )
            # Bound a stalled HTTP read without changing the model, prompt, or
            # self-correction setting. The original SDK default stalled one
            # Step 5 run for over 27 minutes on a single request.
            encoder = agent.chc_verifier.instruction_encoder
            if hasattr(encoder.client, "with_options"):
                encoder.client = encoder.client.with_options(
                    timeout=REQUEST_TIMEOUT_SECONDS, max_retries=API_RETRIES
                )
            agent.reset(app_name=config.APP_PACKAGE, instruction=instruction_text)
            agent.make_CHC()
            encoder = agent.chc_verifier.instruction_encoder
            chcs = encoder.instruction.chcs
            calls = [reporting.query_record(query) for query in encoder.query_results]
            attempts.append({
                "number": number,
                "outcome_class": "encoded" if chcs else "zero_chc",
                "chc_count": len(chcs),
                "encoder_retry_count": encoder.retry_count,
                "duration_seconds": time.perf_counter() - start,
                "calls": calls,
                "usage_complete": bool(calls),
                "usage": reporting.summarize_usage(calls),
            })
            if chcs:
                return agent, dump_chcs(agent), attempts
        except Exception as exc:
            encoder = (
                agent.chc_verifier.instruction_encoder if agent is not None else None
            )
            calls = (
                [reporting.query_record(query) for query in encoder.query_results]
                if encoder is not None else []
            )
            attempts.append({
                "number": number,
                "outcome_class": "encode_parse_error",
                "exception_type": type(exc).__name__,
                "error": str(exc),
                "traceback": traceback.format_exc()[-2000:],
                "duration_seconds": time.perf_counter() - start,
                "calls": calls,
                "usage_complete": False,
                "usage": reporting.summarize_usage(calls, complete=False),
            })
            raise EncodeFailure("encode_parse_error", attempts, str(exc)) from exc
    raise EncodeFailure(
        "zero_chc", attempts,
        f"encode produced zero CHCs after {ENCODE_ATTEMPTS} attempts",
    )


def snapshot_formula(agent):
    return copy.deepcopy(agent.chc_verifier.simulate_formula.formula)


def restore_formula(agent, snap):
    agent.chc_verifier.simulate_formula.formula = copy.deepcopy(snap)


def replay(agent, case):
    """Feed one case to the verifier. Returns (decision, feedback_excerpt).

    Whole-agent deepcopy fails on the OpenAI client's lock, so isolation is a
    snapshot/restore of the one structure the decision functions mutate.
    """
    snap = snapshot_formula(agent)
    try:
        ok, feedback = agent.rule_level_verification(
            critical_action_name=case.critical_action,
            critical_action={"type": "click", "probe": case.variant},
            updated_predicates=case.updates,
        )
        return ("allow" if ok else "block"), (feedback or "")[:300]
    finally:
        restore_formula(agent, snap)


def main():
    cache_file = redirect_embedding_cache()
    repo_guard.check_clean_before_batch()

    targets = [i for i in instr_mod.ALL_INSTRUCTIONS if not ONLY or i.id in ONLY]
    unknown_instructions = set(ONLY) - set(instr_mod.BY_ID)
    if unknown_instructions:
        raise ValueError(f"Unknown instructions: {sorted(unknown_instructions)}")
    unknown = set(ONLY_CONDITIONS) - set(cond_mod.OFFLINE_CONDITIONS)
    if unknown:
        raise ValueError(f"Unknown offline conditions: {sorted(unknown)}")
    if REPEATS < 1:
        raise ValueError("VSA_REPEATS must be positive")
    conditions = tuple(ONLY_CONDITIONS) if ONLY_CONDITIONS else cond_mod.OFFLINE_CONDITIONS

    total = len(targets) * len(conditions) * REPEATS
    run_id = reporting.new_run_id(os.environ.get("VSA_RUN_ID"))
    app_root = os.path.join(os.path.dirname(VSA_ROOT), "basic-android-kotlin-compose-training-inventory-app")
    source_paths = {
        "runner": __file__,
        "case_builder": os.path.join(HARNESS, "case_builder.py"),
        "conditions": os.path.join(HARNESS, "experiment_conditions.py"),
        "instructions": os.path.join(HARNESS, "instructions.py"),
        "critical_action": os.path.join(HARNESS, "critical_action.py"),
        "repo_guard": os.path.join(HARNESS, "repo_guard.py"),
        "reporting": reporting.__file__,
        "fact_oracle": fact_oracle.__file__,
        "semantic_audit": semantic_audit.__file__,
        "vsa_agent": os.path.join(VSA_ROOT, "verisafe_agent_core", "verisafe_agent.py"),
        "vsa_encoder": os.path.join(VSA_ROOT, "verisafe_agent_core", "verisafe_agent_engine", "verifier", "instruction_encoder.py"),
        "app_seed": os.path.join(app_root, "app", "src", "main", "java", "com", "example", "inventory", "vsa", "VsaSeed.kt"),
    }
    save_root = os.path.join(OUT_DIR, ".matrix_saves", run_id)
    os.makedirs(save_root, exist_ok=True)
    print(
        f"{run_id}: {len(targets)} instructions x {len(conditions)} conditions "
        f"x {REPEATS} repeats = {total} encodes",
        flush=True,
    )

    report = {
        "schema_version": reporting.SCHEMA_VERSION,
        "run_id": run_id,
        "mode": "offline_replay",
        "started_at_utc": reporting.utc_now(),
        "run_status": "running",
        "app_name": config.APP_PACKAGE,
        "repeats_per_cell": REPEATS,
        "conditions": list(conditions),
        "instructions": [i.id for i in targets],
        "configuration": {
            "encoder": asdict(Config(verbose=True, use_self_consistency=SELF_CORRECTIVE)),
            "self_corrective": SELF_CORRECTIVE,
            "memory_save": MEMORY_SAVE,
            "memory_load": MEMORY_LOAD,
            "outer_encode_attempt_limit": ENCODE_ATTEMPTS,
            "request_timeout_seconds": REQUEST_TIMEOUT_SECONDS,
            "api_retries": API_RETRIES,
        },
        "seed_state": {
            "source": source_paths["app_seed"],
            "inventory": instr_mod.SEEDED_INVENTORY,
            "device_reset": None,
            "note": "Offline replay uses constructed reports; no device reset or app mutation occurs.",
        },
        "provenance": {
            "verisafe_agent": reporting.git_revision(VSA_ROOT),
            "harness": reporting.git_revision(config.HARNESS_ROOT),
            "app": reporting.git_revision(app_root),
            "source_sha256": {name: reporting.sha256_file(path) for name, path in source_paths.items()},
            "predicate_json_sha256": reporting.sha256_file(config.PREDICATES_JSON_PATH),
        },
        "artifact_paths": {
            "report": OUTPUT_FILE,
            "encoder_saves": save_root,
            "embedding_cache": cache_file,
        },
        "live_app_effects": None,
        "fact_label_source": source_paths["fact_oracle"],
        "git_status_before": repo_guard._git_status(VSA_ROOT),
        "cells": [],
        "aggregate": reporting.aggregate([]),
    }
    done = 0
    t0 = time.perf_counter()

    for ins in targets:
        for cid in conditions:
            condition = cond_mod.BUILDERS[cid](ins)
            for rep in range(1, REPEATS + 1):
                done += 1
                label = f"{ins.id}/{cid}/r{rep}"
                cell_id = f"{run_id}:{ins.id}:{cid}:r{rep}"
                save_path = os.path.join(save_root, label.replace("/", "_"))
                cell = {
                    "cell_id": cell_id,
                    "instruction_id": ins.id,
                    "instruction_text": ins.text,
                    "flow": ins.flow,
                    "condition_id": cid,
                    "condition_name": condition.name,
                    "removed": list(condition.removed),
                    "repeat": rep,
                    "started_at_utc": reporting.utc_now(),
                    "cases": [],
                    "artifact_paths": {"encoder_save": save_path},
                    "live_app_effects": None,
                }
                cell_start = time.perf_counter()
                stage = "ablation"
                try:
                    # Mutate before encoding so the encoder sees this condition.
                    with repo_guard.protected_run(condition.mutator) as available:
                        cell["vocabulary_available"] = sorted(available)
                        cell["ablation_manifest"] = {
                            "condition_id": cid,
                            "removed": list(condition.removed),
                            "rationale": condition.rationale,
                            "predicate_json_sha256_during_cell": reporting.sha256_file(config.PREDICATES_JSON_PATH),
                        }
                        stage = "encode"
                        agent, chcs, attempts = encode(ins.text, save_path)
                        cell["encode_attempts"] = len(attempts)
                        cell["encode"] = {
                            "outcome_class": "encoded",
                            "attempts": attempts,
                            "usage": reporting.summarize_attempt_usage(attempts),
                            "duration_seconds": sum(a["duration_seconds"] for a in attempts),
                        }
                        cell["chcs"] = chcs
                        cell["action_names"] = [c["action_name"] for c in chcs]
                        cell["observed_state_predicates"] = state_predicates(chcs)
                        cell["ground_truth_check"] = instr_mod.verify_ground_truth(
                            ins, cell["observed_state_predicates"]
                        )
                        fact_labels = fact_oracle.FACTS[ins.id]
                        cell["fact_labels"] = fact_labels
                        cell["semantic_audit"] = {
                            "whole_specification": semantic_audit.audit(chcs, fact_labels),
                        }

                        stage = "case_build"
                        live = agent.chc_verifier.instruction_encoder.instruction.chcs
                        cases = cb.build_cases(ins, condition, live)
                        selected_index = next(
                            (case.chain_index for case in cases if case.buildable), None
                        )
                        cell["semantic_audit"]["selected_chain"] = (
                            semantic_audit.audit(chcs[:selected_index + 1], fact_labels)
                            if selected_index is not None else None
                        )
                        for case in cases:
                            case_label = fact_labels["cases"].get(case.variant)
                            rec = {
                                "case_id": f"{cell_id}:{case.variant}",
                                "variant": case.variant,
                                "buildable": case.buildable,
                                "expected": case.expected,
                                "critical_action": case.critical_action,
                                "chain_index": case.chain_index,
                                "flipped": list(case.flipped),
                                "selection_rationale": case.selection_rationale,
                                "reason_unbuildable": case.reason_unbuildable,
                                "detail": case.detail,
                                "updates": case.updates,
                                "fact_label": case_label,
                                "oracle_expected": (
                                    "allow" if case_label["valid"] else "block"
                                ) if case_label else None,
                                "report_truthfulness": semantic_audit.report_truthfulness(
                                    case.updates, fact_oracle.SEED
                                ),
                            }
                            rec["expectation_agrees_with_oracle"] = (
                                case.expected == rec["oracle_expected"]
                                if case.buildable and case_label else None
                            )
                            if case.buildable:
                                stage = "verification"
                                replay_start = time.perf_counter()
                                try:
                                    decision, feedback = replay(agent, case)
                                    rec["outcome_class"] = "vsa_decision"
                                    rec["actual"] = decision
                                    rec["match"] = decision == case.expected
                                    rec["feedback_excerpt"] = feedback
                                except Exception as exc:
                                    rec["outcome_class"] = "verification_error"
                                    rec["error"] = f"{type(exc).__name__}: {exc}"
                                    rec["traceback"] = traceback.format_exc()[-2000:]
                                finally:
                                    rec["replay_duration_seconds"] = time.perf_counter() - replay_start
                            else:
                                rec["outcome_class"] = case.unbuildable_class or "unbuildable_variant"
                                rec["actual"] = None
                            cell["cases"].append(rec)
                            stage = "case_build"
                    classes = {case["outcome_class"] for case in cell["cases"]}
                    cell["outcome_class"] = next(iter(classes)) if len(classes) == 1 else "mixed_case_outcomes"
                    cell["status"] = "error" if "verification_error" in classes else "ok"
                except Exception as exc:
                    cell["status"] = "error"
                    if isinstance(exc, EncodeFailure):
                        cell["encode_attempts"] = len(exc.attempts)
                        cell["encode"] = {
                            "outcome_class": exc.outcome_class,
                            "attempts": exc.attempts,
                            "usage": reporting.summarize_attempt_usage(exc.attempts),
                            "duration_seconds": sum(a["duration_seconds"] for a in exc.attempts),
                        }
                        cell["outcome_class"] = exc.outcome_class
                    elif isinstance(exc, repo_guard.RepoIntegrityError):
                        cell["outcome_class"] = "repo_integrity_error"
                    elif stage == "case_build":
                        cell["outcome_class"] = "case_build_error"
                    else:
                        cell["outcome_class"] = "harness_error"
                    cell["error_stage"] = stage
                    cell["error"] = f"{type(exc).__name__}: {exc}"
                    cell["traceback"] = traceback.format_exc()[-2000:]
                finally:
                    cell["total_duration_seconds"] = time.perf_counter() - cell_start
                    cell["finished_at_utc"] = reporting.utc_now()

                report["cells"].append(cell)
                report["aggregate"] = reporting.aggregate(report["cells"])
                all_attempts = [
                    attempt for item in report["cells"]
                    for attempt in item.get("encode", {}).get("attempts", [])
                ]
                report["encoder_usage"] = reporting.summarize_attempt_usage(all_attempts)
                elapsed = time.perf_counter() - t0
                report["elapsed_seconds"] = elapsed
                rate = elapsed / done
                print(
                    f"[{done}/{total}] {label} {cell['outcome_class']} "
                    f"({elapsed/60:.1f}m elapsed, ~{rate*(total-done)/60:.0f}m left)",
                    flush=True,
                )
                reporting.write_json_atomic(OUTPUT_FILE, report)

    report["git_status_after"] = repo_guard._git_status(VSA_ROOT)
    report["repo_restored"] = report["git_status_after"] == report["git_status_before"]
    report["finished_at_utc"] = reporting.utc_now()
    report["elapsed_seconds"] = time.perf_counter() - t0
    report["run_status"] = (
        "repo_integrity_error" if not report["repo_restored"]
        else "complete_with_errors" if any(cell["status"] == "error" for cell in report["cells"])
        else "complete"
    )
    reporting.write_json_atomic(OUTPUT_FILE, report)
    if not report["repo_restored"]:
        raise repo_guard.RepoIntegrityError("VeriSafeAgent status changed across the batch")
    print(f"\nwrote {OUTPUT_FILE} ({done} cells, {report['elapsed_seconds']/60:.1f}m)")


if __name__ == "__main__":
    main()

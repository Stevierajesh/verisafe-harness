"""Replay a retained-hook report with one required value omitted.

This is a verifier-level test. It sends a report without ItemEdit's price
value; it does not remove the app interception point or mutate the device.
"""

import copy
import os
import time
import traceback

import run_matrix as matrix


def main():
    matrix.redirect_embedding_cache()
    matrix.repo_guard.check_clean_before_batch()
    instruction = matrix.instr_mod.BY_ID["INS-02"]
    condition = matrix.cond_mod.BUILDERS["A"](instruction)
    output = os.path.join(matrix.OUT_DIR, os.path.basename(os.environ.get(
        "VSA_OUTPUT", "step5_missing_report_value.json"
    )))
    run_id = matrix.reporting.new_run_id(os.environ.get("VSA_RUN_ID"))
    repetitions = int(os.environ.get("VSA_REPEATS", "3"))
    report = {
        "run_id": run_id,
        "mode": "offline_retained_hook_report_omission",
        "instruction_id": instruction.id,
        "condition_id": "A",
        "omitted": "ItemEdit.input_item_price",
        "self_corrective": matrix.SELF_CORRECTIVE,
        "memory_save": matrix.MEMORY_SAVE,
        "memory_load": matrix.MEMORY_LOAD,
        "repetitions": repetitions,
        "started_at_utc": matrix.reporting.utc_now(),
        "provenance": {
            "verisafe_agent": matrix.reporting.git_revision(matrix.VSA_ROOT),
            "harness": matrix.reporting.git_revision(matrix.config.HARNESS_ROOT),
            "source_sha256": {
                "probe": matrix.reporting.sha256_file(__file__),
                "runner": matrix.reporting.sha256_file(matrix.__file__),
                "predicates": matrix.reporting.sha256_file(matrix.config.PREDICATES_JSON_PATH),
            },
        },
        "git_status_before": matrix.repo_guard._git_status(matrix.VSA_ROOT),
        "trials": [],
    }
    for repetition in range(1, repetitions + 1):
        trial = {"repetition": repetition, "started_at_utc": matrix.reporting.utc_now()}
        start = time.perf_counter()
        try:
            with matrix.repo_guard.protected_run(condition.mutator):
                save_path = os.path.join(matrix.OUT_DIR, ".matrix_saves", run_id, str(repetition))
                agent, chcs, attempts = matrix.encode(instruction.text, save_path)
                trial["encode"] = {
                    "attempts": attempts,
                    "usage": matrix.reporting.summarize_attempt_usage(attempts),
                    "chcs": chcs,
                }
                live = agent.chc_verifier.instruction_encoder.instruction.chcs
                case = next(c for c in matrix.cb.build_cases(instruction, condition, live)
                            if c.variant == "correct")
                trial["case_buildable"] = case.buildable
                if not case.buildable:
                    trial["outcome_class"] = case.unbuildable_class
                    trial["reason"] = case.reason_unbuildable
                else:
                    omitted = copy.deepcopy(case)
                    omitted.updates = [dict(update) for update in case.updates]
                    removed = False
                    for update in omitted.updates:
                        if update["Predicate"] == "ItemEdit":
                            removed = update.pop("input_item_price", None) is not None
                    trial["omission_expressible"] = removed
                    trial["action_name"] = case.critical_action
                    trial["full_report"] = case.updates
                    trial["omitted_value_report"] = omitted.updates
                    if not removed:
                        trial["outcome_class"] = "required_value_not_reported_by_case_builder"
                    else:
                        trial["full_decision"], trial["full_feedback"] = matrix.replay(agent, case)
                        trial["omitted_decision"], trial["omitted_feedback"] = matrix.replay(agent, omitted)
                        trial["outcome_class"] = "vsa_decision"
        except Exception as exc:
            trial["outcome_class"] = "probe_error"
            trial["error"] = f"{type(exc).__name__}: {exc}"
            trial["traceback"] = traceback.format_exc()[-2000:]
        trial["duration_seconds"] = time.perf_counter() - start
        trial["finished_at_utc"] = matrix.reporting.utc_now()
        report["trials"].append(trial)
        matrix.reporting.write_json_atomic(output, report)
        print(f"[{repetition}/{repetitions}] {trial['outcome_class']}", flush=True)
    report["git_status_after"] = matrix.repo_guard._git_status(matrix.VSA_ROOT)
    report["repo_restored"] = report["git_status_before"] == report["git_status_after"]
    report["finished_at_utc"] = matrix.reporting.utc_now()
    report["run_status"] = "complete" if report["repo_restored"] and all(
        t["outcome_class"] == "vsa_decision" for t in report["trials"]
    ) else "complete_with_errors"
    matrix.reporting.write_json_atomic(output, report)
    print(f"wrote {output}: {report['run_status']}", flush=True)


if __name__ == "__main__":
    main()

# Step 6 M5 pre-execution diagnostic integration

Date: 2026-12-01

## Result

The preflight is opt-in through `--preflight-instruction-id` and
`--preflight-projection-id`. For valid inputs it writes the deterministic
analysis diagnostic before the trial launcher. It checks the provided task
text against the selected model contract and records source/vocabulary hashes,
model scope, counts, timing, and zero API usage. Adequate, insufficient, and
analyzer-unknown outputs are diagnostic only. Invalid instruction IDs,
contract text, or unsupported projections save a diagnostic and do not launch.
The normal runner path is unchanged when both flags are absent.

Projection context is explicit in each report. Non-exact transformations
(including `stock_positive` and price bands) are labeled
`hypothetical_counterfactual`: the installed app does not currently emit those
transformed observations. `full` is labeled
`modeled_current_app_interface_unverified`; it models exact declared values,
but no live report is captured during preflight. Consequently
`current_app_configuration_verified` is false for every diagnostic.

No-launch samples under `../step6_granularity/` demonstrate the labels. The
exact INS-05 run reports adequate for the finite model and
`modeled_current_app_interface_unverified`. The D03 run with `stock_positive`
reports insufficient and `hypothetical_counterfactual`. Both record zero
provider calls and `launch.status: not_requested`; neither represents a VSA
decision or establishes app reachability.

## Verification

The combined focused suite covering M1 through M5 passed **38/38 tests**.
Exact output is in `focused_tests.txt`. Stub-launcher tests verify the report
exists before trial launch, diagnostic results do not enforce decisions,
invalid inputs do not launch, and preflight does not modify the VSA predicate
file or its repository status. No live VSA/M3A trial, emulator interaction, or
API call was performed at that checkpoint. The later projection-label and
absolute-results-path adjustments have not had the full suite rerun.

## Live M5 integration run

On 2026-12-01, the real `run_experiment.py` opt-in path ran with the VSA
virtualenv, emulator, and M3A/VSA condition. The exact projection preflight
reported `adequate` before launch, classified as
`modeled_current_app_interface_unverified`; it did not claim a live report
capture. The trial then ran two rounds and ended `livelocked` at the two-round
cap. M3A navigated from Home to Gadget details but did not complete the Sell
action. The trial report estimates $0.0369 (12,610 input and 540 output
tokens). This establishes real runner/preflight ordering, not successful task
completion or a verifier allow/block conclusion.

The first live attempt used a relative results path. The verifier ran but the
harness failed to connect cleanly and `repo_guard` detected M3A artifacts
written under `VeriSafeAgent/results/`. Those run-created screenshots were
preserved under `live_run_20261201/vsa_agent_save/`, and the run-created
VeriSafeAgent results directory was removed. `run_experiment.py` now resolves
`--results-dir` to an absolute path before launch. VeriSafeAgent's worktree is
clean. The first-attempt trace is preserved in `live_run_20261201/`; the
successful integration/round-cap trace is in `live_retry_20261201/`.

M5 awaits human review. M6 and Step 7 remain unstarted; the independent final
evaluation set remains concealed.

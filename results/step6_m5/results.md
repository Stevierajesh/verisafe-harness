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

The no-launch sample at
`../step6_granularity/20261201T233610-972000aa76/diagnostic.json` is an adequate
result for INS-05 (`Sell one Gadget`): 15 feasible states, zero provider calls,
`launch.requested: false`, and `launch.status: not_requested`. It does not
represent a VSA decision or establish app reachability.

## Verification

The combined focused suite covering M1 through M5 passed **38/38 tests**.
Exact output is in `focused_tests.txt`. Stub-launcher tests verify the report
exists before trial launch, diagnostic results do not enforce decisions,
invalid inputs do not launch, and preflight does not modify the VSA predicate
file or its repository status. No live VSA/M3A trial, emulator interaction, or
API call was performed.

M5 awaits human review. M6 and Step 7 remain unstarted; the independent final
evaluation set remains concealed.

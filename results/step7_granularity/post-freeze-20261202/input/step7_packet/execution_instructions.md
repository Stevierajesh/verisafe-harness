# Step 7 execution and evidence instructions

## Artifact provenance

- Frozen harness commit: `1020b2b93ca3e6861d8adc5be1781518226d9b5b`.
- The manifest is a **post-freeze ChatGPT-authored evaluation candidate set**. Its author has previously reviewed the code; do not claim blinded or wholly independent evaluation.
- The file contains `expected` labels because the frozen M6 checker requires them. The separate `reviewer_key.md` explains the hypotheses. Reading the manifest after freeze is permitted; the agent must not retune the implementation to make predictions match.
- The sealed SHA-256 is recorded in `SHA256SUMS.txt`. Preserve the original manifest bytes and all per-run inputs.

## Run the checker (no paid calls)

With `verisafe-harness` checked out exactly at the frozen revision, use:

```bash
git rev-parse HEAD
python src/harness/run_granularity_m6.py \
  --fixture-manifest /absolute/path/to/step7_manifest.json \
  --run-id step7-postfreeze-checker-01
```

The current runner writes under `results/step6_m6/<run-id>/` even for a `held_out`-labeled manifest. Copy the immutable run outputs into a separate Step 7 evaluation directory with manifest and hashes. Preserve both original paths in the audit trail; do **not** modify the frozen runner just to rename output paths.

Inspect per-case `task_aware_analyzer`, comparator predictions, candidate/feasible/infeasible counts, and witness validity. Expected labels are **provisional** until app-level review.

## Optional native VSA stage (uses GPT-4o)

Only if the environment and budget permit, and preferably after app-report compatibility has been verified:

```bash
python src/harness/run_granularity_m6.py \
  --fixture-manifest /absolute/path/to/step7_manifest.json \
  --vsa-cell-manifest /absolute/path/to/step7_vsa_cells.json \
  --vsa --run-id step7-postfreeze-vsa-01
```

This replays modeled predicate reports into VSA, **not real Android UI actions**. Check action name, critical-action selection, generated CHC, allow/block result, non-decision outcomes, memory-off/self-correction settings, GPT-4o usage, and per-cell VSA repository restoration. Because vocabularies and prompts can change encoder actions, report same-contract full controls and any changed action symbols. Do not pool these with model adequacy predictions.

## App-evidence gate — *not completed in this packet*

For each candidate collision, arrange the Android app into both paired pre-action states. Capture *before-action* database rows, selected item, screen, and pending inputs/confirmation. Capture exact app-emitted report JSON under the intended temporary report-builder transformation, not just a Python projection. Independently verify the retention/merge behavior, then capture the proposed GUI click, the critical-action annotation, CHC, and VSA decision. Restore app baseline after each run. For `ST7-08`, capture why the false-confirmation branch is not a reachable `onDelete` callback; it is deliberately excluded, not a valid counterexample.

Use `evidence_register.csv` to record what is still missing. Do not change code at the freeze revision to match observed results; record discrepancies and mark the relevant case unknown/inconclusive at the app-level.

## Reporting limits

Report the complete three-outcome confusion matrix, abstentions, conservative recall, precision, and false-alarm rate on valid binary-labeled cases. Report unknown-expected cases separately and distinguish modeled witness revalidation from **app-checked reachable** witnesses. Avoid population-rate claims from this small, non-blinded sample.

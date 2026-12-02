# M6 development comparison results

Date: 2026-12-02

**Correction status:** RUN-033 below supersedes the pre-correction M6 scores
and VSA outcomes recorded later in this file. The original outputs remain
available as historical runs.

M6 implements two definition-only baselines, the finite-state task-aware
analyzer scoring arm, and an opt-in native VSA decision arm. All measurements
below use known D/H development and regression fixtures. The held-out Step 7
evaluation set was not accessed.

## Checker comparison

The final checker artifact is
`m6-final-20261202-r1/development_comparison.json`. It scores 14 fixtures:
13 binary-labeled cases and H07, which is independently labeled unknown and
excluded from binary metrics.

| Checker | Adequate correctly accepted | Insufficient detected | Adequate false alarms | Positive precision | Conservative recall |
|---|---:|---:|---:|---:|---:|
| Schema/existence | 6/6 | 0/7 | 0/6 | undefined (no positive predictions) | 0/7 |
| Manual required fields | 6/6 | 0/7 | 0/6 | undefined (no positive predictions) | 0/7 |
| Task-aware analyzer | 6/6 | 7/7 | 0/6 | 7/7 | 7/7 |

The two simple checkers inspect declared definitions and fields, not field
semantics or projected values. Their misses therefore include schema-present
coarsenings. The analyzer's perfect development score is a regression result
on the cases used to implement it, not evidence of generalization. Manual
checker dependencies are privileged, manually authored inputs; authoring time
was not measured.

## Native VSA decision baseline

Primary artifact: `m6-vsa-final-20261201/native_vsa_development.json`.
Settings were self-correction on, memory save/load off, GPT-4o, one encode per
cell. Per-cell encode-time records include VSA/app source hashes and revisions;
the artifact also records hashes of the M6 harness source files at finalization.
Nine cells reached verifier replay; H07 was `mismatched_report` and H03
was `unbuildable`, both outside the VSA decision denominator. The nine cells
produced 18 replay decisions: 3 `vsa_allow` and 15 `vsa_block`. There were four
paired cases with identical modeled observations; VSA blocked both states in
all four. Under the finite reference labels, six authorized states were
blocked and no unauthorized state was allowed. These are reference-model
cross-tabs, not independently measured Android truth or a coverage score.

The four collision pairs are D03 stock-positive, D04 price-band, H06 joint,
and H01 identity-presence. Their identical observations did not force VSA to
the same outcome because the encoder may generate different action rules.
In this single encode per cell, all four pairs had block/block outcomes,
including valid states that were therefore false blocks against the finite
oracle. Replays were isolated by restoring formula state. Every one of the
nine encoded cells recorded the VSA repository and predicate JSON restored.

The selected action symbol changed from full control to transformed case in
D04 (`UpdateItem`/`UpdateItemPrice`) and H06 (`ConfirmUpdate`/`UpdateItem`).
Those pairs are confounded for causal comparison of predicate granularity.
One encode per cell also cannot estimate encoder stability: D04-full's paired
outcome differed between the earlier complete development batch and the
primary batch. Repeats are needed in the later evaluation.

The primary run used 40 recorded API calls and 134,215 tokens (126,392 prompt,
7,823 completion). Across 11 fixture cells, wall time summed to 182.99 seconds
and CPU time to 0.93 seconds. The 18 decisions are the decision denominator;
encoding outcomes and unsupported/unbuildable cases are reported separately.

An earlier complete 11-cell batch is retained at
`m6-vsa-development-3-20261201/`. It used 43 calls and 139,098 tokens, but its
aggregate omitted the decision summary because the aggregation code failed.
It is not pooled with the primary batch. A later primary batch reaggregated
the saved per-cell artifacts and records the full summary above.

## Verification and scope

The focused M1–M6 unit suite passed 43 tests; exact output is
`focused_tests.txt`. The deterministic checker CLI output and JSON artifacts
are under `m6-final-20261202-r1/`. The VSA arm did not use emulator-observed
reports: its paired inputs are finite-model projected traces. Only the prior
M1/M2 price-band change has captured app report-builder evidence; the other
transformed VSA cases are counterfactual. No result here establishes app
reachability or the behavior of the complete deployed pipeline.

The code accepts an explicit fixture manifest; a custom fixture manifest
paired with VSA also requires an explicit VSA-cell manifest. The regression
test exercises this interface with a temporary copy of a public D03 fixture.
No held-out manifest was present, discovered, or read. The checker/runner and
development outputs are ready for review; Step 7 held-out execution remains
pending independent authorship and approval of the freeze.

## RUN-033 — M6 correction pass

The cell-manifest variable collision is fixed by keeping
`cell_manifest_file` and `replay_artifact_file` separate. A regression test
preloads a cached cell artifact, calls the VSA arm without encoding or API
use, and verifies that returned manifest path/hash identify the supplied
manifest rather than the replay file.

`build_fixture()` now returns projection-aligned vocabularies. Schema-present
coarsenings retain the declared fields and types but explicitly describe their
transformed meanings: positive stock is encoded as numeric 0/1; the price
field is a band lower bound; and H06 describes both transformations. The
identity-presence vocabulary uses summary predicates and excludes exact
target-bearing definitions that do not appear in its reports. The dropped
SelectedItem-report control describes that omission while exact target
identity remains in other emitted reports. A no-API compatibility artifact
confirms the VSA native parser accepts all 12 cell vocabularies, including the
full-vocabulary controls. VSA's actual encoder inputs also retain these
descriptions in the per-call records.

Updated checker output is
`m6-corrected-final-20261202/development_comparison.json`. On the 13 binary
fixtures (H07 unknown excluded), the task-aware analyzer matches 13/13. The
schema/existence and manual required-field checkers each detect 2/7
insufficient cases, accept all six adequate cases, and have no false alarms.
Those two detections are identity conditions whose exact schema definitions
are absent from the transformed vocabulary; they miss the five
schema-present/field-present coarsenings. Their precision is 2/2 and
conservative recall is 2/7. This is development-only scoring.

The corrected native VSA batch is
`m6-corrected-vsa-20261202/native_vsa_development.json`; it ran all 12 declared
cells, with ten encodes/replays, H07 `mismatched_report`, and H03
`unbuildable`. The new H01-full cell uses the same finite state pair with the
baseline vocabulary and exact projection. Manifest path and SHA-256 were
checked against the actual frozen manifests and are recorded in the result.

The 20 replay decisions were 7 allows and 13 blocks. By finite reference-model
labels, authorized states had 6 allows and 4 blocks; unauthorized states had
1 allow and 9 blocks. The unauthorized allow occurred in the
identity-presence coarsening. This is an offline verifier allow against the
reference model; no Android action was executed and it is not evidence of an
unsafe app mutation. These labels are not independently verified Android
outcomes. Four paired cells had identical observations; three blocked both
states and H01 identity-presence allowed both. Every one of ten encoded cells
verified repository and predicate restoration. Action symbols differed
between D03-full/stock-positive and D04-full/price-band; H06 and H01 symbols
matched their full controls. Preserve this action-name confound.

The corrected run recorded 57 GPT-4o calls and 186,005 tokens (174,272 prompt,
11,733 completion), with 120.18 seconds summed wall time and 1.14 seconds CPU
time across 12 cells. The parser compatibility artifact is
`m6-corrected-20261202/compatibility/vsa_parser_compatibility.json`. The
focused M1–M6 suite passed 46/46 tests; exact output is
`m6-corrected-20261202/focused_tests.txt`. The held-out evaluation remains
untouched. Corrected source and development outputs are ready for the final
M6 freeze; none of these VSA decisions represents an app execution result.

## RUN-034 — declarative manifest adapter

`src/harness/granularity_manifest.py` adds a recipe-free manifest form for
new evaluation cases. A case may provide a contract object (instruction ID
and text, operation, target, and required values) and explicit raw states
(stored rows, selected item, screen, and pending/confirmation fields). The
adapter builds `InstructionContract`, `InventoryState`, and `StoredRow`
objects without consulting the development `CONTRACTS` table or recipe names.
It validates field names and primitive types, requires finite nonnegative
decimal prices, and rejects any state the reference feasibility rules mark
unreachable. The analyzer and its grouping/witness algorithms are unchanged.

The regression uses temporary case ID `TEMP-DECLARATIVE-PRICE-17` and
instruction ID `TEMP-INSTRUCTION-17`, absent from the D/H manifests and
`CONTRACTS`. Its instruction requires Gadget at $17.25 with at least four
units before Save. Explicit feasible states use pending prices $17.25 and
$18.25, both at stock 4, under the existing $10.00–$19.99 band projection.
The adapter accepts this new contract/state pair, the M6 CLI scores the
temporary manifest without code changes, and the analyzer returns an
insufficient collision with a revalidated witness. A separate test confirms
an absent selected row is rejected as infeasible. No held-out cases were
created, loaded, or inspected.

The complete focused M1–M6 suite passed **48/48 tests**; exact output is
`m6-declarative-adapter-20261202/focused_tests.txt`. This satisfies the M6
custom-manifest interface gate. Step 7 remains unrun; the implementation can
now be frozen without revealing the independent evaluation set.

## RUN-035 — infeasibility traps and manifest partition reporting

Date: 2026-12-02. The declarative adapter now treats a well-formed but
infeasible state as an evaluation-domain trap: it records the original state
index and feasibility reason, excludes that state from analysis and witness
generation, and keeps malformed values as input errors. Case rows report
candidate, feasible, and excluded state counts. The existing M4 recipe path
retains its original candidate accounting.

M6 case rows, checker output, CLI summary, and native VSA arm now inherit the
partition from the manifest. An optional `evaluation_role` (`development`,
`regression`, `held_out`, or `unknown`) controls the held-out metadata; when
omitted, recognized partition labels are inferred and ambiguous labels remain
unknown rather than being labeled development. Synthetic regressions verify
an infeasibility trap is absent from a revalidated witness and that an
explicit held-out label reaches the case row and CLI artifact. The declared
held-out example is synthetic test data; the independent Step 7 cases remain
unread and unrun.

The focused M1–M6 suite passed **49/49 tests**. Exact output:
`m6-manifest-traps-partition-20261202/focused_tests.txt`. This runner
correction is complete; freeze this revision before the independent evaluator
loads the Step 7 manifest.

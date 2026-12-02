# M6 development comparison results

Date: 2026-12-02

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

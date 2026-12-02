# Step 7 post-freeze evaluation report — 2026-12-02

## Scope and integrity

The checker ran against frozen harness revision `1020b2b93ca3e6861d8adc5be1781518226d9b5b`. No analyzer source was changed. The supplied manifest SHA-256 is `d246a0a77d852cb222783b23accf88d5d02705c2789e29175231de3d0cc39843` (matches the user-supplied digest); the packet ZIP SHA-256 is recorded in the input packet checksums. The VSA cell manifest SHA-256 is `c1ef185f24cbb8de795555d5810c252b3a7a1bfcacef9666c5aa55e9e997b122`.

The packet was authored by ChatGPT after earlier code review, so these cases are post-freeze but neither independent nor blind. Labels are provisional reference-model labels. The packet's `SHA256SUMS.txt` was verified before execution. Exact input files and all run artifacts are retained under `input/` and `native_vsa/`; this report's sibling `SHA256SUMS.post-freeze.txt` records output hashes.

## Checker predictions vs provisional labels

The checker was run first with frozen revision `1020b2b` before opening the packet's reviewer key. On the eight binary cases, the task-aware analyzer matched all 8 provisional labels (4 adequate, 4 insufficient); it had no binary abstentions or false alarms. It found and independently revalidated all four insufficiency witnesses within the same finite reference model. ST7-08 considered three declared states, retained two feasible states, and excluded the infeasible unconfirmed-delete state. ST7-09 was `unknown` as expected.

The schema-existence and manual-required-fields baselines each matched 5/8 binary labels: they identified all four adequate cases and only one of four insufficient cases (recall 0.25). Their three false negatives were ST7-02, ST7-03, and ST7-07. These results measure this small, authored fixture set only.

| Case | Provisional | Schema | Manual | Frozen analyzer | Feasible / excluded |
|---|---|---|---|---|---:|
| ST7-01 | adequate | adequate | adequate | adequate | 3 / 0 |
| ST7-02 | insufficient | adequate | adequate | insufficient | 2 / 0 |
| ST7-03 | insufficient | adequate | adequate | insufficient | 2 / 0 |
| ST7-04 | adequate | adequate | adequate | adequate | 2 / 0 |
| ST7-05 | insufficient | insufficient | insufficient | insufficient | 2 / 0 |
| ST7-06 | adequate | adequate | adequate | adequate | 3 / 0 |
| ST7-07 | insufficient | adequate | adequate | insufficient | 2 / 0 |
| ST7-08 | adequate | adequate | adequate | adequate | 2 / 1 |
| ST7-09 | unknown | adequate | adequate | unknown | 2 / 0 |

## Android reachability and report evidence

The states were reached through the Android UI on an emulator. For report transformations, each APK was built in a temporary worktree from the frozen app source and modified only in the report builder; the app's primary checkout remained clean. The exact-report baseline was also captured. Thus the captures show that the UI states are reachable and what each temporary builder emitted. They do not establish that the transformed predicates are the current deployed app interface.

Captured report pairs agree with the intended projection behavior:

- ST7-01/02: positive-stock Sell reports `item_quantity=1` for Gadget quantities 2 and 6; Widget identity remains explicit.
- ST7-03: pending prices $11.40 and $17.80 both report as `10.00`, with entered quantity `5` retained.
- ST7-04: dropping `SelectedItem` leaves exact `InventoryItem` and `InventoryAction` identity channels.
- ST7-05: Gadget and Widget deletion reports are identical under identity-presence coarsening when their price and quantity match; the summary predicates contain no name field.
- ST7-06: Gadget prices $21.25 and $28.40 both report as `20.00`, while identity/action fields remain exact.
- ST7-07: the two stock/price states both report stored quantity `1`, pending price `10.00`, and pending quantity `1`.
- ST7-08: canceling the confirmation emitted no Delete action; accepting it emitted `is_confirmed=true`. The infeasible state is not a reachable Delete callback.
- ST7-09: the contradictory projection emitted `-1` while the UI's stored Gadget quantity was 2. This confirms the negative control's inconsistency; the checker/VSA appropriately did not treat it as a valid projection.

The capture server withheld each app action after reporting, so no Sell/Delete/Save action was committed during these report captures. The report JSONL traces, before/after screenshots, UI hierarchies, and APKs are retained alongside the report. The app was restored on the emulator to a freshly built baseline APK from app revision `cf6c1e6aba56778f16ba09145b1057ed435be64b`; its APK SHA-256 is in `app_variants/` and in the hash manifest. The emulator app data was cleared and reseeded. The app source worktree was restored and is clean.

## Native VSA replay (separate offline stage)

VSA parsed all 16 declared vocabularies before execution. Native replay used VSA revision `b72849895703786e0c3214d5071f1e0267ed82bc`, GPT-4o, temperature 0, seed 42, self-correction enabled, and memory save/load disabled. There was one repeat per cell. VSA received modeled report observations and replayed them in its formula; this was not a live Android VSA or app-action trial.

Across the 28 allow/block decisions, VSA allowed 13 and blocked 15. Relative to the finite reference labels, it allowed 3 unauthorized states and blocked 4 authorized states. These are offline verifier outcomes, not observed app executions.

| Case / cell | Frozen prediction | VSA result on paired states | Mismatch / interpretation |
|---|---|---|---|
| ST7-01 candidate, full | adequate | allow authorized; block unauthorized | Both separate the pair correctly. |
| ST7-02 candidate | insufficient | block unauthorized and authorized | Authorized case false block. |
| ST7-02 full | — | block unauthorized; allow authorized | Separates the pair. |
| ST7-03 candidate | insufficient | allow unauthorized and authorized | Unauthorized case allow; observations collide as designed. |
| ST7-03 full | — | block authorized; allow unauthorized | Both decisions disagree with the reference labels; VSA selected `DoNotSaveChanges` as the critical action. |
| ST7-04 candidate, full | adequate | allow authorized; block unauthorized | Decisions separate correctly; selected critical action name differs between candidate and full control. |
| ST7-05 candidate | insufficient | `no_constraining_rule` | Inconclusive: no paired allow/block verdict was produced. |
| ST7-05 full | — | block authorized; allow unauthorized | Both decisions disagree; generated selected action was `RejectDeletion`. |
| ST7-06 candidate, full | adequate | allow authorized; block unauthorized | Both separate the pair correctly. |
| ST7-07 candidate | insufficient | block unauthorized and authorized | Authorized case false block. |
| ST7-07 full | — | block unauthorized; allow authorized | Separates the pair. |
| ST7-08 full candidate | adequate | allow authorized; block unauthorized | Separates the feasible pair; infeasible confirmation state excluded. |
| ST7-09 unknown | unknown | `mismatched_report` | Inconclusive; unsupported contradictory observation, no decision. |

The overall finite-model cross-tab records 3 unauthorized allows and 4 authorized blocks. In particular, the VSA result is not a monotonic consequence of the analyzer's adequate/insufficient label: ST7-02 and ST7-07 coarse candidates conservatively blocked both states, ST7-03 allowed both, and ST7-05 generated no constraining rule. Full-report controls also disagreed in ST7-03 and ST7-05. The successful replay used 88 recorded API calls, 247,931 known tokens, and 175.61 seconds of accumulated cell time. One initial system-Python attempt stopped before API use because `Levenshtein` was unavailable; the successful retry used the VSA virtual environment and a fresh run ID. Detailed CHCs, feedback, per-call timing, encode attempts, source hashes, and restoration checks are in `native_vsa/vsa_cases/` and `native_vsa/native_vsa_development.json`. Fifteen cells reached replay and all 15 record VSA repository restoration; ST7-09 stopped at projection validation and made no VSA replay.

## Claims and limits

Supported: the frozen finite-state analyzer predicted these provisional labels; the specific UI states were reachable; temporary report-builder variants emitted the captured values; and the offline VSA replay produced the listed verifier outcomes.

Not supported: independent generalization, current deployed predicate-coarsening, or any claim that Android actually executed an unauthorized operation. No live app-bound VSA guard/action trial was performed. The 16-cell VSA result shows both false allows and false blocks under the finite reference model, plus two non-decision cells; it is not a security outcome for the running app.

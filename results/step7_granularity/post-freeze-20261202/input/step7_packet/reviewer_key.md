# Step 7 reviewer key — provisional, post-freeze cases

**Authorship disclosure:** Prepared by ChatGPT on December 2, 2026, after the implementation was frozen at `1020b2b93ca3e6861d8adc5be1781518226d9b5b`. This same assistant previously reviewed the analyzer and suggested changes. It did not implement the code, but it has seen development cases and is **not a fully independent/blinded evaluator**. These cases are newly authored post-freeze; do not describe them as a strictly independent blind test.

**What is and isn't verified:** Labels below are reasoned from explicit instruction contracts and proposed states. They were checked with a separate model-level reconstruction in `model_label_crosscheck.json`. They are **not** independently verified Android app truth, and no Android UI/database evidence or native VSA replay has been collected for these cases. Do not count an app-level success/bug until evidence is captured and reviewed.

| Case | Predicted | Reasoning | Reviewer focus |
|---|---|---|---|
| ST7-01 | Adequate | Gadget stock 2/8 are both valid Sell cases; Widget selection cannot authorize Gadget Sell and retains different identity. Positive-only stock is sufficient for one-unit Sale over the enumerated states. | Adequate coarse control; avoid false alarms |
| ST7-02 | Insufficient | With a 4-unit threshold, Gadget stock 2 is reject and 6 is allow, but both report positive stock `1`. | Schema-present coarsening; Android stock setup 2 and 6 |
| ST7-03 | Insufficient | Gadget edit price $11.40 matches exact instruction and $17.80 does not; both report the `$10.00` band lower bound. | Price edit state; check pre-Save trace and pending form fields |
| ST7-04 | Adequate | Delete Gadget is allowed and Delete Widget rejected; `drop_selected_identity` removes one redundant channel but InventoryItem/InventoryAction identify the actual selected target. | **Critical-action/CHC disambiguation case:** capture proposed click, critical label, generated chain, selected committing rule, verdict |
| ST7-05 | Insufficient | Widget and Gadget have equal price ($22.60) and quantity (6); identity-presence summaries coincide, despite Delete Gadget requiring a specific target. | Identity schema/report compatibility; do not treat the synthetic summary as live app output without an instrumented report builder |
| ST7-06 | Adequate | Gadget's $21.25/$28.40 prices share `$20.00` bucket yet target and confirmation are exact; selected Widget state is distinguishable and unauthorized. | Irrelevant-value coarse control and false-alarm sensitivity |
| ST7-07 | Insufficient | Gadget stored stock 2 vs 7 and pending price $17.45 vs $14.35 collapse to identical positive stock and price band, but instruction demands stock >= 4 and exactly $14.35. | Joint value-loss; confirm both facts independently influence reference authorization |
| ST7-08 | Adequate | Confirmed Delete Gadget vs confirmed Delete Widget remain distinguishable. The false-confirmation Gadget candidate is infeasible at the onDelete callback and must be excluded. | **Infeasibility trap**, test exclusion recorded with original index `2` |
| ST7-09 | Unknown | Negative inventory quantities conflict with app/report semantics for this deliberately contradictory projection. | Unknown control; no attempt to claim a valid app-state witness |

## Review status and required actions

The model-only cross-check predicts the labels above for the explicitly supplied finite states. **Final labels remain provisional** until an evaluator validates the stated app requirements and the model's callback assumptions. Obtain actual paired-state traces for at least one emitted witness (preferably several), with state setup (SQLite records and screen view), VSA-compatible report-builder configuration, captured emitted JSON and retained observation, CHC, critical-action label, and verifier outcome. An app-level witness is only supported when both states are reachable and the live reports agree with the proposed projection. Unreached or contradictory cases must be marked unknown/inconclusive for the app-level claim rather than promoted on model results alone.

Only `ST7-03` resembles an earlier temporary Android price-band report capture; that prior evidence used *different prices* and **does not validate these new states**. All other projections are modeled/counterfactual until instrumented and checked on-device.

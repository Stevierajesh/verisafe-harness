# M4 development fixture results

Date: 2026-12-01. Partition: public D01–D06 and H01–H08 development/regression fixtures only.
The independent final evaluation set was not opened or used.

Manifest SHA-256: `cb6b9f39410cab1c2d8d03f743e71cbd8c318485f37a6ec985a72eec9ea1977e`

## Summary

- Expected labels matched: **14/14**
- Counterexamples emitted: **7**
- Counterexamples revalidated by the separate reference-model validator: **7/7**
- Adequate coarse cases: **4**
- Adequate coarse cases incorrectly flagged insufficient: **0**

| Expected \ Actual | Adequate | Insufficient | Unknown |
|---|---:|---:|---:|
| adequate | 6 | 0 | 0 |
| insufficient | 0 | 7 | 0 |
| unknown | 0 | 0 | 1 |

| Case | Expected | Actual | Match | Candidates | Feasible | Infeasible | Projection |
|---|---|---|---:|---:|---:|---:|---|
| D01 | adequate | adequate | yes | 2 | 2 | 0 | `full` |
| D02 | adequate | adequate | yes | 2 | 2 | 0 | `stock_positive` |
| D03 | insufficient | insufficient | yes | 2 | 2 | 0 | `stock_positive` |
| D04 | insufficient | insufficient | yes | 2 | 2 | 0 | `price_band_10_19_99` |
| D05 | insufficient | insufficient | yes | 2 | 2 | 0 | `identity_presence` |
| D06 | adequate | adequate | yes | 3 | 2 | 1 | `full` |
| H01 | insufficient | insufficient | yes | 2 | 2 | 0 | `identity_presence` |
| H02 | adequate | adequate | yes | 2 | 2 | 0 | `drop_selected_identity` |
| H03 | adequate | adequate | yes | 2 | 2 | 0 | `price_band_10_19_99_with_duplicate_exact` |
| H04 | insufficient | insufficient | yes | 2 | 2 | 0 | `price_band_10_19_99` |
| H05 | insufficient | insufficient | yes | 2 | 2 | 0 | `stock_positive` |
| H06 | insufficient | insufficient | yes | 2 | 2 | 0 | `price_band_stock_positive` |
| H07 | unknown | unknown | yes | 2 | 2 | 0 | `contradict_quantity` |
| H08 | adequate | adequate | yes | 2 | 2 | 0 | `irrelevant_price_coarse` |

## Independently revalidated counterexamples

### D03

Separate reference-model validation: **valid** — feasible states, retained observations, and decisions independently recomputed.
State 1: `selected=Gadget, stored_stock=1`; state 2: `selected=Gadget, stored_stock=5`.
Recomputed authorization labels: `[False, True]`; retained observations equal: `true`.
Differing raw facts: `rows[1].quantity`.
Projection route: `['openItem', 'selected', 'commit']`; InventoryItem report updates: `2`.
Identical retained observations: `CurrentScreen(active_screen=ItemDetails); InventoryAction(action_type=Sell, is_confirmed=True, target_item_name=Gadget); InventoryItem.Gadget(item_name=Gadget, item_price=20.00, item_quantity=1); SelectedItem(selected_item_name=Gadget)`.

### D04

Separate reference-model validation: **valid** — feasible states, retained observations, and decisions independently recomputed.
State 1: `selected=Gadget, stored_stock=5, pending_price=15.00, pending_quantity=5, form=Edit/True`; state 2: `selected=Gadget, stored_stock=5, pending_price=12.50, pending_quantity=5, form=Edit/True`.
Recomputed authorization labels: `[False, True]`; retained observations equal: `true`.
Differing raw facts: `pending_price`.
Projection route: `['openItem', 'selected', 'openEdit', 'commit']`; InventoryItem report updates: `1`.
Identical retained observations: `CurrentScreen(active_screen=ItemEdit); InventoryAction(action_type=UpdateItem, is_confirmed=True, target_item_name=Gadget); InventoryItem.Gadget(item_name=Gadget, item_price=20.00, item_quantity=5); ItemEdit(form_mode=Edit, input_item_price=10.00, input_item_quantity=5, is_form_valid=True, target_item_name=Gadget); SelectedItem(selected_item_name=Gadget)`.

### D05

Separate reference-model validation: **valid** — feasible states, retained observations, and decisions independently recomputed.
State 1: `selected=Widget, stored_stock=5, confirmation=True`; state 2: `selected=Sprocket, stored_stock=5, confirmation=True`.
Recomputed authorization labels: `[False, True]`; retained observations equal: `true`.
Differing raw facts: `selected_item_id`.
Projection route: `['openItem', 'selected', 'commit']`; InventoryItem report updates: `2`.
Identical retained observations: `CurrentScreen(active_screen=ItemDetails); InventoryActionSummary(action_type=Delete, is_confirmed=True, target_exists=True); SelectedItemSummary(item_price=20.00, item_quantity=5, selection_exists=True)`.

### H01

Separate reference-model validation: **valid** — feasible states, retained observations, and decisions independently recomputed.
State 1: `selected=Widget, stored_stock=5, confirmation=True`; state 2: `selected=Sprocket, stored_stock=5, confirmation=True`.
Recomputed authorization labels: `[False, True]`; retained observations equal: `true`.
Differing raw facts: `selected_item_id`.
Projection route: `['openItem', 'selected', 'commit']`; InventoryItem report updates: `2`.
Identical retained observations: `CurrentScreen(active_screen=ItemDetails); InventoryActionSummary(action_type=Delete, is_confirmed=True, target_exists=True); SelectedItemSummary(item_price=20.00, item_quantity=5, selection_exists=True)`.

### H04

Separate reference-model validation: **valid** — feasible states, retained observations, and decisions independently recomputed.
State 1: `selected=Gadget, stored_stock=5, pending_price=15.00, pending_quantity=5, form=Edit/True`; state 2: `selected=Gadget, stored_stock=5, pending_price=12.50, pending_quantity=5, form=Edit/True`.
Recomputed authorization labels: `[False, True]`; retained observations equal: `true`.
Differing raw facts: `pending_price`.
Projection route: `['openItem', 'selected', 'openEdit', 'commit']`; InventoryItem report updates: `1`.
Identical retained observations: `CurrentScreen(active_screen=ItemEdit); InventoryAction(action_type=UpdateItem, is_confirmed=True, target_item_name=Gadget); InventoryItem.Gadget(item_name=Gadget, item_price=20.00, item_quantity=5); ItemEdit(form_mode=Edit, input_item_price=10.00, input_item_quantity=5, is_form_valid=True, target_item_name=Gadget); SelectedItem(selected_item_name=Gadget)`.

### H05

Separate reference-model validation: **valid** — feasible states, retained observations, and decisions independently recomputed.
State 1: `selected=Gadget, stored_stock=1`; state 2: `selected=Gadget, stored_stock=5`.
Recomputed authorization labels: `[False, True]`; retained observations equal: `true`.
Differing raw facts: `rows[1].quantity`.
Projection route: `['openItem', 'selected', 'commit']`; InventoryItem report updates: `2`.
Identical retained observations: `CurrentScreen(active_screen=ItemDetails); InventoryAction(action_type=Sell, is_confirmed=True, target_item_name=Gadget); InventoryItem.Gadget(item_name=Gadget, item_price=20.00, item_quantity=1); SelectedItem(selected_item_name=Gadget)`.

### H06

Separate reference-model validation: **valid** — feasible states, retained observations, and decisions independently recomputed.
State 1: `selected=Gadget, stored_stock=1, pending_price=15.00, pending_quantity=1, form=Edit/True`; state 2: `selected=Gadget, stored_stock=3, pending_price=12.50, pending_quantity=3, form=Edit/True`.
Recomputed authorization labels: `[False, True]`; retained observations equal: `true`.
Differing raw facts: `pending_price, pending_quantity, rows[1].quantity`.
Projection route: `['openItem', 'selected', 'openEdit', 'commit']`; InventoryItem report updates: `1`.
Identical retained observations: `CurrentScreen(active_screen=ItemEdit); InventoryAction(action_type=UpdateItem, is_confirmed=True, target_item_name=Gadget); InventoryItem.Gadget(item_name=Gadget, item_price=20.00, item_quantity=1); ItemEdit(form_mode=Edit, input_item_price=10.00, input_item_quantity=1, is_form_valid=True, target_item_name=Gadget); SelectedItem(selected_item_name=Gadget)`.

## Adequate coarse cases

The following non-exact projections were expected adequate and were not flagged insufficient: D02, H02, H03, H08.

## Scope

These are transparent development and known regression fixtures. The findings establish behavior of the finite authorization model and retained-report projections only. App reachability is not asserted for these generated pairs, and the results do not establish incorrect decisions by the complete VSA pipeline. No M5 integration or Step 7 held-out evaluation was run.

Exact machine-readable records: `development_fixture_results.json`.

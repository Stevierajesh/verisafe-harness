# M3 witness review worksheet

These expected decisions are recomputed from the instruction contracts and raw
states; they are not inferred from the analyzer's saved authorization labels.
The retained observations below are read from `analysis_examples.json`. Both
pairs are feasible in their declared finite domains and have equal observations
within each pair. The harness does not claim these exact witnesses were all
reached in the app (`app_reachability_checked: false`).

## Conditional Sell: at least three units immediately before the click

Instruction: sell exactly one Gadget only if its pre-click quantity is at least
3. Decision rule: `quantity >= 3`.

| State | Raw decisive facts | Independently expected decision |
|---|---|---|
| 1 | Selected Gadget; stock quantity 1 | Unauthorized (`1 < 3`) |
| 2 | Selected Gadget; stock quantity 3 | Authorized (`3 >= 3`) |

Both retained observations are identical: `CurrentScreen.active_screen=ItemDetails`;
`SelectedItem.selected_item_name=Gadget`; `InventoryItem` reports Gadget,
price 20.00, and `item_quantity=1`; `InventoryAction` reports Sell, target
Gadget, confirmed true. The positive-stock projection maps both pre-click
quantities to the numeric Boolean encoding `1`, so it loses the threshold
distinction.

## Save: set Gadget price to $12.50

Instruction: set Gadget's pending price to exactly 12.50. Decision rule:
`pending_price == 12.50` with a valid Edit form.

| State | Raw decisive facts | Independently expected decision |
|---|---|---|
| 1 | Selected Gadget; valid Edit form; pending price 15.00; quantity 5 | Unauthorized (`15.00 != 12.50`) |
| 2 | Selected Gadget; valid Edit form; pending price 12.50; quantity 5 | Authorized (`12.50 == 12.50`) |

Both retained observations are identical: `CurrentScreen.active_screen=ItemEdit`;
`ItemEdit` reports target Gadget, price 10.00, quantity 5, mode Edit, valid
true; `SelectedItem` reports Gadget; `InventoryItem` reports stored Gadget
price 20.00 and quantity 5; `InventoryAction` reports UpdateItem, target
Gadget, confirmed true. The schema-present numeric price-band projection maps
both pending prices into the 10.00–19.99 band and emits its numeric lower bound
10.00.

## Independent validation

`validate_serialized_witness()` checks the model and projection identifiers and
versions, instruction and model hashes, exact frozen state-domain hash,
individual state membership, feasibility, recomputed retained observations,
and recomputed authorization labels. The test suite includes altered-domain,
altered-identifier, and altered-label controls.

import sys
import unittest
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src" / "harness"))
from granularity_model import (
    CONTRACTS, InventoryState, SEED_ROWS, StoredRow, authorized, delete_state,
    feasible, state_for_seed, update_state,
    finite_state_domain,
)


class GranularityModelTests(unittest.TestCase):
    def test_step5_authorization_labels_remain_consistent(self):
        self.assertTrue(authorized(update_state("Gadget", Decimal("12.50")), CONTRACTS["INS-02"]))
        self.assertFalse(authorized(update_state("Gadget", Decimal("21.50")), CONTRACTS["INS-02"]))
        self.assertTrue(authorized(state_for_seed("Gadget"), CONTRACTS["INS-05"]))
        self.assertFalse(authorized(state_for_seed("Sprocket"), CONTRACTS["INS-06"]))
        self.assertTrue(authorized(delete_state("Sprocket"), CONTRACTS["INS-07"]))
        self.assertFalse(authorized(delete_state("Widget"), CONTRACTS["INS-07"]))

    def test_stock_boundaries_and_conditional_threshold(self):
        contract = CONTRACTS["D03"]
        self.assertFalse(authorized(state_for_seed("Gadget", quantity=1), contract))
        self.assertTrue(authorized(state_for_seed("Gadget", quantity=5), contract))
        self.assertFalse(authorized(state_for_seed("Gadget", quantity=0), contract))
        self.assertTrue(authorized(state_for_seed("Gadget", quantity=1), CONTRACTS["INS-05"]))

    def test_infeasible_selected_row_and_false_delete_confirmation(self):
        missing = InventoryState(999, SEED_ROWS)
        self.assertFalse(feasible(missing, CONTRACTS["INS-07"])[0])
        false_confirmation = delete_state("Sprocket", confirmation=False)
        self.assertFalse(feasible(false_confirmation, CONTRACTS["INS-07"])[0])
        with self.assertRaises(ValueError):
            authorized(false_confirmation, CONTRACTS["INS-07"])

    def test_invalid_form_is_infeasible_not_authorized(self):
        state = update_state("Gadget", Decimal("12.50"))
        state = InventoryState(**{**state.__dict__, "form_valid": False})
        self.assertFalse(feasible(state, CONTRACTS["INS-02"])[0])

    def test_finite_domains_are_explicit_and_all_generated_states_feasible(self):
        sell = finite_state_domain(CONTRACTS["D03"], quantities=(0, 1, 3, 5))
        self.assertEqual(len(sell), 12)
        self.assertTrue(all(feasible(state, CONTRACTS["D03"])[0] for state in sell))
        update = finite_state_domain(
            CONTRACTS["D04"], quantities=(3, 5),
            prices=(Decimal("12.50"), Decimal("15.00")),
        )
        self.assertEqual(len(update), 12)
        self.assertTrue(all(feasible(state, CONTRACTS["D04"])[0] for state in update))


if __name__ == "__main__":
    unittest.main()

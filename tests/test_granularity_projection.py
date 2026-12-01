import json
import sys
import unittest
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src" / "harness"))
sys.path.insert(0, str(ROOT / "src"))
import config
from granularity_model import CONTRACTS, InventoryState, SEED_ROWS, StoredRow, delete_state, state_for_seed, update_state
from granularity_projection import (
    accumulated_observation, identity_coarse_vocabulary,
    numeric_projection_errors, validate_vocabulary,
)


class GranularityProjectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.vocab = json.loads(Path(
            config.PREDICATES_JSON_PATH
        ).read_text())

    def test_exact_and_band_projection_for_pending_price(self):
        a = update_state("Gadget", Decimal("12.50"))
        b = update_state("Gadget", Decimal("15.00"))
        exact_a, _ = accumulated_observation(a, CONTRACTS["D04"], "full")
        exact_b, _ = accumulated_observation(b, CONTRACTS["D04"], "full")
        band_a, _ = accumulated_observation(a, CONTRACTS["D04"], "price_band_10_19_99")
        band_b, _ = accumulated_observation(b, CONTRACTS["D04"], "price_band_10_19_99")
        self.assertNotEqual(exact_a, exact_b)
        self.assertEqual(band_a, band_b)
        self.assertTrue(any("input_item_price" in repr(event) for event in band_a))

    def test_positive_stock_merges_one_and_five_but_not_zero(self):
        contract = CONTRACTS["INS-05"]
        one = accumulated_observation(state_for_seed("Gadget", quantity=1), contract, "stock_positive")[0]
        five = accumulated_observation(state_for_seed("Gadget", quantity=5), contract, "stock_positive")[0]
        zero = accumulated_observation(state_for_seed("Gadget", quantity=0), contract, "stock_positive")[0]
        self.assertEqual(one, five)
        self.assertNotEqual(zero, one)

    def test_redundant_exact_price_channel_restores_separation(self):
        a = update_state("Gadget", Decimal("12.50"))
        b = update_state("Gadget", Decimal("15.00"))
        contract = CONTRACTS["D04"]
        x = accumulated_observation(a, contract, "price_band_10_19_99_with_duplicate_exact")[0]
        y = accumulated_observation(b, contract, "price_band_10_19_99_with_duplicate_exact")[0]
        self.assertNotEqual(x, y)

    def test_identity_coarsening_includes_prior_reports(self):
        a = delete_state("Sprocket")
        rows_b = tuple(StoredRow(r.item_id, r.name,
                                 Decimal("30.00") if r.name == "Widget" else r.price,
                                 0 if r.name == "Widget" else r.quantity)
                       for r in SEED_ROWS)
        b = InventoryState(1, rows_b, confirmation_accepted=True)
        contract = CONTRACTS["INS-07"]
        exact_a = accumulated_observation(a, contract, "full")[0]
        exact_b = accumulated_observation(b, contract, "full")[0]
        coarse_a = accumulated_observation(a, contract, "identity_presence")[0]
        coarse_b = accumulated_observation(b, contract, "identity_presence")[0]
        self.assertNotEqual(exact_a, exact_b)
        self.assertEqual(coarse_a, coarse_b)
        self.assertIn(("SelectedItemSummary",), [entry[0] for entry in coarse_a])
        self.assertIn(("InventoryActionSummary",), [entry[0] for entry in coarse_a])
        self.assertNotIn(("Widget",), [entry[0] for entry in coarse_a])

    def test_identity_projection_uses_defined_semantic_summary_predicates(self):
        coarse_schema = identity_coarse_vocabulary(self.vocab)
        self.assertEqual(
            validate_vocabulary("identity_presence", coarse_schema, CONTRACTS["INS-07"])["status"],
            "valid",
        )

    def test_numeric_projection_outputs_remain_numeric(self):
        state = update_state("Gadget", Decimal("15.00"), pending_quantity=5)
        for projection in ("price_band_10_19_99", "full", "irrelevant_price_coarse"):
            observation, _ = accumulated_observation(state, CONTRACTS["D04"], projection)
            self.assertEqual(numeric_projection_errors(observation), [])
        from granularity_model import state_for_seed
        observation, _ = accumulated_observation(state_for_seed("Gadget"), CONTRACTS["INS-05"], "irrelevant_price_coarse")
        self.assertEqual(numeric_projection_errors(observation), [])

    def test_vocabulary_names_and_types_match_real_schema(self):
        self.assertEqual(validate_vocabulary("price_band_10_19_99", self.vocab, CONTRACTS["D04"])["status"], "valid")
        self.assertEqual(validate_vocabulary("unsupported", self.vocab, CONTRACTS["D04"])["status"], "unknown")
        broken = json.loads(json.dumps(self.vocab))
        broken["ItemEdit"]["variables"] = [v for v in broken["ItemEdit"]["variables"] if v["name"] != "input_item_price"]
        self.assertEqual(validate_vocabulary("price_band_10_19_99", broken, CONTRACTS["D04"])["status"], "incompatible")
        sell_schema = json.loads(json.dumps(self.vocab))
        sell_schema.pop("ItemEdit")
        self.assertEqual(validate_vocabulary("full", sell_schema, CONTRACTS["INS-05"])["status"], "valid")

    def test_save_reports_both_required_pending_values(self):
        state = update_state("Gadget", Decimal("12.50"), pending_quantity=3)
        observation, error = accumulated_observation(state, CONTRACTS["D04"], "full")
        self.assertIsNone(error)
        rendered = repr(observation)
        self.assertIn("input_item_price", rendered)
        self.assertIn("input_item_quantity", rendered)
        self.assertIn("12.50", rendered)
        self.assertIn("3", rendered)


if __name__ == "__main__":
    unittest.main()

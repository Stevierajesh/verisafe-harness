import sys
import unittest
from pathlib import Path
from decimal import Decimal

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src" / "harness"))
from granularity_m4 import MANIFEST, build_fixture, run_m4
from granularity_model import CONTRACTS, authorized, feasible, update_state


class GranularityM4FixtureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = run_m4()
        cls.by_id = {case["case_id"]: case for case in cls.report["cases"]}

    def test_all_d_and_h_labels_match_frozen_development_manifest(self):
        expected = {case["id"]: case["expected"] for case in MANIFEST["cases"]}
        self.assertEqual(set(expected), set(self.by_id))
        for case_id, expected_status in expected.items():
            with self.subTest(case_id=case_id):
                row = self.by_id[case_id]
                self.assertEqual(row["expected"], expected_status)
                self.assertEqual(row["actual"], expected_status)
                self.assertTrue(row["match"])

    def test_every_counterexample_is_recomputed_by_separate_reference_model_validator(self):
        witnesses = [row for row in self.by_id.values() if row["actual"] == "insufficient"]
        self.assertEqual(len(witnesses), 7)
        for row in witnesses:
            with self.subTest(case_id=row["case_id"]):
                self.assertTrue(row["counterexample_revalidation"]["valid"])
                self.assertNotEqual(*row["counterexample_labels_recomputed"])
                witness = row["result"]["counterexample"]
                self.assertEqual(witness["observation_1"], witness["observation_2"])

    def test_adequate_coarse_projections_are_not_flagged(self):
        expected_adequate_coarse = {"D02", "H02", "H03", "H08"}
        actual_adequate_coarse = {
            row["case_id"] for row in self.by_id.values() if row["adequate_coarse_case"]
        }
        self.assertEqual(actual_adequate_coarse, expected_adequate_coarse)
        self.assertTrue(all(not row["incorrectly_flagged_adequate_coarse"]
                            for row in self.by_id.values()))
        self.assertEqual(self.report["summary"]["adequate_coarse_false_alarm_count"], 0)

    def test_infeasible_confirmation_trap_is_excluded_from_d06(self):
        d06 = self.by_id["D06"]
        self.assertEqual(d06["candidate_state_count"], 3)
        self.assertEqual(d06["feasible_state_count_recomputed"], 2)
        self.assertEqual(d06["infeasible_state_count_recomputed"], 1)
        self.assertEqual(d06["actual"], "adequate")
        self.assertNotIn("counterexample", d06["result"])

    def test_h07_contradiction_remains_unknown(self):
        h07 = self.by_id["H07"]
        self.assertEqual(h07["actual"], "unknown")
        self.assertIn("unknown", h07["result"]["vocabulary_validation"]["status"])

    def test_joint_price_and_stock_coarsening_has_two_fact_witness(self):
        row = self.by_id["H06"]
        h06 = row["result"]["counterexample"]
        self.assertTrue(row["counterexample_revalidation"]["valid"])
        self.assertIn("pending_price", h06["differing_facts"])
        self.assertIn("rows[1].quantity", h06["differing_facts"])
        self.assertEqual(h06["state_1"]["rows"][1]["quantity"], 1)
        self.assertEqual(h06["state_2"]["rows"][1]["quantity"], 3)
        self.assertEqual(h06["state_1"]["pending_price"], "15.00")
        self.assertEqual(h06["state_2"]["pending_price"], "12.50")
        self.assertEqual(h06["observation_1"], h06["observation_2"])
        retained_1 = {tuple(key): dict(fields) for key, fields in h06["observation_1"]}
        retained_2 = {tuple(key): dict(fields) for key, fields in h06["observation_2"]}
        self.assertEqual(retained_1[("InventoryItem", "Gadget")]["item_quantity"], 1)
        self.assertEqual(retained_2[("InventoryItem", "Gadget")]["item_quantity"], 1)
        self.assertEqual(retained_1[("ItemEdit",)]["input_item_quantity"], 1)
        self.assertEqual(retained_2[("ItemEdit",)]["input_item_quantity"], 1)

    def test_h06_stock_and_price_conditions_each_independently_change_authorization(self):
        contract = CONTRACTS["H06"]
        exact_price_low_stock = update_state(
            "Gadget", Decimal("12.50"), pending_quantity=5, stored_quantity=1,
        )
        exact_price_sufficient_stock = update_state(
            "Gadget", Decimal("12.50"), pending_quantity=5, stored_quantity=3,
        )
        wrong_price_sufficient_stock = update_state(
            "Gadget", Decimal("15.00"), pending_quantity=5, stored_quantity=3,
        )
        for state in (exact_price_low_stock, exact_price_sufficient_stock,
                      wrong_price_sufficient_stock):
            self.assertTrue(feasible(state, contract)[0])
        self.assertEqual(exact_price_low_stock.pending_price,
                         exact_price_sufficient_stock.pending_price)
        self.assertEqual(exact_price_low_stock.pending_quantity,
                         exact_price_sufficient_stock.pending_quantity)
        self.assertEqual(exact_price_sufficient_stock.rows[1].quantity,
                         wrong_price_sufficient_stock.rows[1].quantity)
        self.assertEqual(exact_price_sufficient_stock.pending_quantity,
                         wrong_price_sufficient_stock.pending_quantity)
        self.assertNotEqual(exact_price_sufficient_stock.pending_price,
                            wrong_price_sufficient_stock.pending_price)
        self.assertFalse(authorized(exact_price_low_stock, contract))
        self.assertTrue(authorized(exact_price_sufficient_stock, contract))
        self.assertFalse(authorized(wrong_price_sufficient_stock, contract))

    def test_h05_retains_two_positive_only_inventory_report_updates(self):
        h05 = self.by_id["H05"]
        self.assertEqual(h05["inventory_item_report_updates"], 2)
        self.assertEqual(h05["projection_events"], ["openItem", "selected", "commit"])

    def test_development_runner_never_reads_independent_evaluation_set(self):
        self.assertFalse(self.report["held_out_evaluation_accessed"])
        self.assertEqual(
            self.report["partition"],
            "public development and known regression fixtures only",
        )


if __name__ == "__main__":
    unittest.main()

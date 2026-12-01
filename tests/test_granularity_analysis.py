import copy
import json
import sys
import unittest
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src" / "harness"))
sys.path.insert(0, str(ROOT / "src"))
import config
from granularity_analysis import analyze, validate_serialized_witness
from granularity_model import CONTRACTS, finite_state_domain


class GranularityAnalysisTests(unittest.TestCase):
    def test_adequate_positive_stock_for_one_unit_sell(self):
        contract = CONTRACTS["INS-05"]
        domain = finite_state_domain(contract, quantities=(1, 3, 5))
        result = analyze(contract, domain, "stock_positive")
        self.assertEqual(result["status"], "adequate")
        self.assertTrue(result["search_complete"])
        self.assertGreater(result["observation_class_count"], 0)

    def test_insufficient_positive_stock_for_three_unit_threshold(self):
        contract = CONTRACTS["D03"]
        domain = finite_state_domain(contract, quantities=(1, 3, 5))
        result = analyze(contract, domain, "stock_positive")
        self.assertEqual(result["status"], "insufficient")
        validation = validate_serialized_witness(
            result, contract, domain, projection_id="stock_positive",
        )
        self.assertTrue(validation["valid"], validation["reason"])
        witness = result["counterexample"]
        self.assertEqual(witness["observation_1"], witness["observation_2"])
        self.assertNotEqual(witness["authorization_1"], witness["authorization_2"])
        self.assertEqual(witness["validation"]["valid"], True)

    def test_insufficient_price_band_witness_is_numeric_and_serializable(self):
        contract = CONTRACTS["D04"]
        domain = finite_state_domain(
            contract, quantities=(5,),
            prices=(Decimal("12.50"), Decimal("15.00")),
        )
        result = analyze(contract, domain, "price_band_10_19_99")
        self.assertEqual(result["status"], "insufficient")
        self.assertTrue(validate_serialized_witness(
            result, contract, domain, projection_id="price_band_10_19_99",
        )["valid"])
        json.dumps(result, allow_nan=False)

    def test_serialized_witness_tampering_is_detected(self):
        contract = CONTRACTS["D03"]
        domain = finite_state_domain(contract, quantities=(1, 3))
        result = analyze(contract, domain, "stock_positive")
        altered = copy.deepcopy(result)
        altered["counterexample"]["authorization_1"] = not altered["counterexample"]["authorization_1"]
        self.assertFalse(validate_serialized_witness(
            altered, contract, domain, projection_id="stock_positive",
        )["valid"])

    def test_witness_must_belong_to_case_domain_and_match_identifiers(self):
        contract = CONTRACTS["D03"]
        domain = finite_state_domain(contract, quantities=(1, 3))
        result = analyze(contract, domain, "stock_positive")
        outside_state = finite_state_domain(contract, quantities=(0, 1, 3))
        validation = validate_serialized_witness(
            result, contract, outside_state, projection_id="stock_positive",
        )
        self.assertFalse(validation["valid"])
        self.assertIn("domain hash mismatch", validation["reason"])
        narrower = (domain[0],)
        validation = validate_serialized_witness(
            result, contract, narrower, projection_id="stock_positive",
        )
        self.assertFalse(validation["valid"])
        self.assertIn("domain hash mismatch", validation["reason"])
        wrong_projection = validate_serialized_witness(
            result, contract, domain, projection_id="full",
        )
        self.assertFalse(wrong_projection["valid"])
        wrong_model = validate_serialized_witness(
            result, contract, domain, projection_id="stock_positive", model_id="other-model",
        )
        self.assertFalse(wrong_model["valid"])
        altered_hash = copy.deepcopy(result)
        altered_hash["projection_hash"] = "0" * 64
        wrong_hash = validate_serialized_witness(
            altered_hash, contract, domain, projection_id="stock_positive",
        )
        self.assertFalse(wrong_hash["valid"])

    def test_supplied_vocabulary_must_cover_emitted_predicate_fields(self):
        contract = CONTRACTS["INS-05"]
        domain = finite_state_domain(contract, quantities=(1, 3))
        result = analyze(contract, domain, "stock_positive", vocabulary={})
        self.assertEqual(result["status"], "unknown")
        self.assertEqual(result["vocabulary_validation"]["status"], "incompatible")
        self.assertTrue(any("missing predicate" in finding
                            for finding in result["vocabulary_validation"]["findings"]))
        self.assertEqual(result["scope"], "supplied-vocabulary compatibility gate")

    def test_supplied_compatible_vocabulary_is_checked(self):
        contract = CONTRACTS["INS-05"]
        domain = finite_state_domain(contract, quantities=(1, 3))
        vocabulary = json.loads(Path(config.PREDICATES_JSON_PATH).read_text())
        result = analyze(contract, domain, "stock_positive", vocabulary=vocabulary)
        self.assertEqual(result["vocabulary_validation"]["status"], "valid")
        self.assertIn("vocabulary compatibility checked", result["scope"])

    def test_resource_exhaustion_and_incomplete_domains_are_unknown(self):
        contract = CONTRACTS["D03"]
        domain = finite_state_domain(contract, quantities=(0, 1, 3, 5))
        bounded = analyze(contract, domain, "stock_positive", max_states=1)
        timed = analyze(contract, domain, "stock_positive", timeout_seconds=1e-12)
        complete_subset = finite_state_domain(contract, quantities=(3, 5))
        incomplete = analyze(contract, complete_subset, "stock_positive", domain_complete=False)
        unsupported = analyze(contract, domain, "unsupported")
        self.assertEqual(bounded["status"], "unknown")
        self.assertFalse(bounded["search_complete"])
        self.assertEqual(timed["status"], "unknown")
        self.assertEqual(bounded["vocabulary_validation"]["status"], "not_supplied")
        self.assertEqual(incomplete["status"], "unknown")
        self.assertEqual(unsupported["status"], "unknown")

    def test_no_feasible_states_and_zero_bound_are_unknown(self):
        contract = CONTRACTS["D03"]
        empty = analyze(contract, [], "stock_positive")
        invalid_bound = analyze(contract, [], "stock_positive", max_states=0)
        self.assertEqual(empty["status"], "unknown")
        self.assertEqual(invalid_bound["status"], "unknown")

    def test_repeated_runs_have_same_witness(self):
        contract = CONTRACTS["D04"]
        domain = finite_state_domain(contract, quantities=(5,), prices=(Decimal("12.50"), Decimal("15.00")))
        first = analyze(contract, domain, "price_band_10_19_99")
        second = analyze(contract, domain, "price_band_10_19_99")
        self.assertEqual(first["counterexample"], second["counterexample"])


if __name__ == "__main__":
    unittest.main()

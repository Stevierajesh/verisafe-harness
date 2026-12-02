import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "src" / "harness"))

from granularity_m6 import (  # noqa: E402
    build_development_comparison, manual_required_field_check,
    schema_existence_check,
)
from granularity_m4 import build_fixture, MANIFEST  # noqa: E402


class GranularityM6Tests(unittest.TestCase):
    def test_frozen_development_cases_score_all_three_checker_arms(self):
        result = build_development_comparison()
        self.assertEqual(result["case_count"], 14)
        self.assertFalse(result["held_out_evaluation_accessed"])
        self.assertEqual(result["scores"]["task_aware_analyzer"]["confusion_matrix"]["insufficient"]["insufficient"], 7)
        self.assertEqual(result["scores"]["schema_existence"]["confusion_matrix"]["adequate"]["insufficient"], 0)
        self.assertEqual(result["scores"]["manual_required_fields"]["confusion_matrix"]["adequate"]["insufficient"], 0)

    def test_definition_checkers_miss_projection_coarsening(self):
        fixture = next(row for row in MANIFEST["cases"] if row["id"] == "D03")
        contract, _states, vocabulary = build_fixture(fixture)
        self.assertEqual(schema_existence_check(vocabulary, contract.operation)["status"], "clear")
        self.assertEqual(manual_required_field_check(vocabulary, contract.operation)["status"], "clear")
        result = build_development_comparison()
        d03 = next(row for row in result["cases"] if row["case_id"] == "D03")
        self.assertEqual(d03["task_aware_analyzer"], "insufficient")
        self.assertEqual(d03["projection_context"], "hypothetical_counterfactual")

    def test_schema_checker_flags_missing_and_wrongly_typed_fields(self):
        fixture = next(row for row in MANIFEST["cases"] if row["id"] == "D03")
        contract, _states, vocabulary = build_fixture(fixture)
        altered = json.loads(json.dumps(vocabulary))
        altered["InventoryItem"]["variables"] = [
            field for field in altered["InventoryItem"]["variables"]
            if field["name"] != "item_quantity"
        ]
        result = schema_existence_check(altered, contract.operation)
        self.assertEqual(result["status"], "issues")
        self.assertIn("missing_field", {finding["kind"] for finding in result["findings"]})

        altered["InventoryItem"]["variables"].append({"name": "item_quantity", "type": "Text"})
        result = schema_existence_check(altered, contract.operation)
        self.assertIn("type_mismatch", {finding["kind"] for finding in result["findings"]})

    def test_checker_metrics_exclude_unknown_labeled_case(self):
        result = build_development_comparison()
        scores = result["scores"]["task_aware_analyzer"]
        self.assertEqual(scores["excluded_unknown_labeled_count"], 1)
        self.assertEqual(scores["binary_case_count"], 13)
        self.assertEqual(scores["abstention_rate"], 0.0)

    def test_checker_accepts_only_the_explicit_manifest(self):
        fixture = next(row for row in MANIFEST["cases"] if row["id"] == "D03")
        with tempfile.TemporaryDirectory() as temporary:
            manifest_path = Path(temporary) / "public_subset.json"
            manifest_path.write_text(json.dumps({
                "partition": "public development subset",
                "cases": [fixture],
            }))
            result = build_development_comparison(manifest_path)
        self.assertEqual(result["case_count"], 1)
        self.assertEqual(result["partition"], "public development subset")
        self.assertEqual([case["case_id"] for case in result["cases"]], ["D03"])
        self.assertFalse(result["held_out_evaluation_accessed"])


if __name__ == "__main__":
    unittest.main()

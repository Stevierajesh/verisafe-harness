"""The matrix report must not turn harness outcomes into VSA decisions."""

import sys
import unittest
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src" / "harness"))

import matrix_reporting as reporting


class MatrixReportingTests(unittest.TestCase):
    def test_aggregate_uses_only_actual_verifier_decisions_as_denominator(self):
        cells = [{
            "outcome_class": "mixed_case_outcomes",
            "cases": [
                {"outcome_class": "no_constraining_rule", "actual": None},
                {"outcome_class": "unbuildable_variant", "actual": None},
                {"outcome_class": "vsa_decision", "actual": "allow", "expected": "block"},
                {"outcome_class": "vsa_decision", "actual": "block", "expected": "allow"},
            ],
        }]
        result = reporting.aggregate(cells)
        self.assertEqual(result["cases_total"], 4)
        self.assertEqual(result["harness_only_cases"], 2)
        self.assertEqual(result["vsa_decisions"], {
            "denominator": 2,
            "allow": 1,
            "block": 1,
            "unsafe_approval": 1,
            "false_rejection": 1,
        })

    def test_unavailable_usage_is_null_with_known_partial_tokens(self):
        calls = [{"usage": {
            "prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12,
        }}]
        self.assertEqual(reporting.summarize_usage(calls)["tokens"]["total_tokens"], 12)
        partial = reporting.summarize_usage(calls, complete=False)
        self.assertEqual(partial["status"], "unavailable")
        self.assertIsNone(partial["tokens"])
        self.assertEqual(partial["known_tokens"]["total_tokens"], 12)
        self.assertIsNone(reporting.summarize_usage([])["tokens"])

    def test_run_id_validation(self):
        self.assertEqual(reporting.new_run_id("RUN-019"), "RUN-019")
        with self.assertRaises(ValueError):
            reporting.new_run_id("bad/name")


if __name__ == "__main__":
    unittest.main()

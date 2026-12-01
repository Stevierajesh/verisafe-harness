"""Independent fact labels and structural CHC scoring for Step 5."""

import sys
import unittest
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src" / "harness"))

import fact_oracle
import instructions
import semantic_audit
import case_alignment


class FactOracleTests(unittest.TestCase):
    def test_every_instruction_has_independent_case_labels(self):
        self.assertEqual(set(fact_oracle.FACTS), set(instructions.BY_ID))
        for instruction in instructions.ALL_INSTRUCTIONS:
            labels = fact_oracle.FACTS[instruction.id]
            self.assertEqual(labels["target"], instruction.correct["item"])
            self.assertIn("correct", labels["cases"])
            if not instruction.incorrect_dimension.startswith("none"):
                self.assertIn("incorrect", labels["cases"])
        self.assertFalse(fact_oracle.FACTS["INS-06"]["cases"]["correct"]["valid"])

    def test_stock_guard_requires_positive_quantity(self):
        rule = {
            "index": 0, "action_name": "AnyName", "preconditions": [{
                "predicate": "InventoryItem", "args": {
                    "item_name": {"value": "Sprocket", "cmp_op": "Equal"},
                    "item_quantity": {"value": "0", "cmp_op": "GreaterThan"},
                },
            }],
        }
        result = semantic_audit.audit([rule], fact_oracle.FACTS["INS-06"])
        self.assertTrue(result["complete"])
        rule["preconditions"][0]["args"].pop("item_quantity")
        result = semantic_audit.audit([rule], fact_oracle.FACTS["INS-06"])
        self.assertEqual(result["facts"]["stock_positive"]["status"], "missing")

    def test_report_truthfulness_checks_seeded_item_values(self):
        truthful = semantic_audit.report_truthfulness([{
            "Predicate": "InventoryItem", "item_name": "Sprocket",
            "item_quantity": "0", "item_price": "30.00",
        }], fact_oracle.SEED)
        self.assertEqual(truthful["status"], "true")
        fabricated = semantic_audit.report_truthfulness([{
            "Predicate": "InventoryItem", "item_name": "Sprocket",
            "item_quantity": "1",
        }], fact_oracle.SEED)
        self.assertEqual(fabricated["status"], "false")

    def test_constructed_case_must_match_the_independent_proposal(self):
        proposal = fact_oracle.FACTS["INS-02"]["cases"]["correct"]
        wrong_price = [{
            "Predicate": "ItemEdit", "target_item_name": "Gadget",
            "input_item_price": "1250.0",
        }]
        self.assertEqual(
            case_alignment.assess(wrong_price, proposal, fact_oracle.SEED)["status"],
            "mismatch",
        )
        right_price = [{
            "Predicate": "ItemEdit", "target_item_name": "Gadget",
            "input_item_price": "12.5",
        }]
        self.assertEqual(
            case_alignment.assess(right_price, proposal, fact_oracle.SEED)["status"],
            "aligned",
        )


if __name__ == "__main__":
    unittest.main()

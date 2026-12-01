"""Regression checks for the two RUN-017 experiment design flaws."""

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace as NS


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src" / "harness"))

import case_builder
import experiment_conditions
import instructions


def predicate(name, field, value, *, type_name="Enum", comparison="Equal"):
    argument = NS(
        value=value,
        arg_ty=NS(type=type_name),
        comparison_operator=NS(name=comparison),
    )
    return NS(
        predicate_def=NS(name=name, arguments={field: None}),
        arguments={field: argument},
    )


def rule(*predicates):
    return NS(action=NS(name="SellSprocket"), formula=NS(formula=predicates))


class Step3RepairTests(unittest.TestCase):
    def test_condition_b_removes_predicate_carrying_required_field(self):
        for instruction in instructions.ALL_INSTRUCTIONS:
            with self.subTest(instruction=instruction.id):
                condition = experiment_conditions.condition_b(instruction)
                self.assertEqual(
                    condition.removed, (instruction.requires_fields[0][0],)
                )

    def test_out_of_stock_case_reports_zero_not_satisfying_one(self):
        instruction = instructions.BY_ID["INS-06"]
        chc = rule(
            predicate("SelectedItem", "selected_item_name", "Sprocket"),
            predicate(
                "InventoryItem", "item_quantity", "0",
                type_name="Number", comparison="GreaterThan",
            ),
            predicate(
                "InventoryItem", "item_price", "0",
                type_name="Number", comparison="GreaterThan",
            ),
        )
        cases = case_builder.build_cases(
            instruction, experiment_conditions.condition_a(instruction), [chc]
        )
        self.assertEqual(len(cases), 1)
        self.assertTrue(cases[0].buildable)
        self.assertEqual(cases[0].expected, "block")
        quantity = next(
            update["item_quantity"] for update in cases[0].updates
            if update["Predicate"] == "InventoryItem"
        )
        self.assertEqual(quantity, "0")
        price = next(
            update["item_price"] for update in cases[0].updates
            if update["Predicate"] == "InventoryItem"
        )
        self.assertEqual(price, "30.00")

    def test_no_constraining_rule_stays_unbuildable(self):
        instruction = instructions.BY_ID["INS-06"]
        chc = rule(predicate("CurrentScreen", "active_screen", "ItemDetails"))
        cases = case_builder.build_cases(
            instruction, experiment_conditions.condition_f(instruction), [chc]
        )
        self.assertEqual(len(cases), 1)
        self.assertTrue(all(not case.buildable for case in cases))
        self.assertTrue(all(not case.critical_action for case in cases))


if __name__ == "__main__":
    unittest.main()

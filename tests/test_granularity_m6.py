import json
import hashlib
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "src" / "harness"))

from granularity_m6 import (  # noqa: E402
    build_development_comparison, manual_required_field_check,
    schema_existence_check,
)
from granularity_m4 import build_fixture, MANIFEST  # noqa: E402
from granularity_projection import accumulated_observation  # noqa: E402
from harness.granularity_m6_vsa import (  # noqa: E402
    parse_vocabulary_with_vsa, run_vsa_development_arm,
)
from harness.granularity_m6_vsa import VSA_CELL_MANIFEST  # noqa: E402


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

    def test_report_coarsening_and_vocabulary_semantics_match(self):
        cases = {case["id"]: case for case in MANIFEST["cases"]}
        d03 = cases["D03"]
        contract, states, vocabulary = build_fixture(d03)
        self.assertIn("not an exact quantity", vocabulary["InventoryItem"]["description"])
        obs_a = accumulated_observation(states[0], contract, d03["projection"])[0]
        obs_b = accumulated_observation(states[1], contract, d03["projection"])[0]
        self.assertEqual(obs_a, obs_b)
        self.assertEqual(
            dict(next(fields for key, fields in obs_a if key[0] == "InventoryItem"))["item_quantity"],
            1,
        )

        d04 = cases["D04"]
        _contract, _states, vocabulary = build_fixture(d04)
        self.assertIn("lower bound", vocabulary["ItemEdit"]["description"])
        full = dict((v["name"], v["type"]) for v in build_fixture({**d04, "projection": "full"})[2]["ItemEdit"]["variables"])
        coarse = dict((v["name"], v["type"]) for v in vocabulary["ItemEdit"]["variables"])
        self.assertEqual(full, coarse)

        h06 = cases["H06"]
        _contract, _states, vocabulary = build_fixture(h06)
        self.assertIn("0/1 positive-stock marker", vocabulary["InventoryItem"]["description"])
        self.assertIn("configured band lower bound", vocabulary["ItemEdit"]["description"])

        h01 = cases["H01"]
        _contract, _states, vocabulary = build_fixture(h01)
        self.assertNotIn("InventoryItem", vocabulary)
        self.assertIn("SelectedItemSummary", vocabulary)
        self.assertEqual(
            build_fixture({**h01, "projection": "full", "vocabulary": "baseline"})[2]["InventoryItem"]["variables"],
            build_fixture({**d03, "projection": "full"})[2]["InventoryItem"]["variables"],
        )

    def test_coarsened_vocabulary_and_full_controls_parse_with_vsa(self):
        cases = {case["id"]: case for case in MANIFEST["cases"]}
        for case_id in ("D03", "D04", "H01", "H02", "H06"):
            fixture = cases[case_id]
            _contract, _states, vocabulary = build_fixture(fixture)
            parsed = parse_vocabulary_with_vsa(vocabulary)
            self.assertEqual(parsed["status"], "parsed", case_id)
            if case_id == "D03":
                self.assertEqual(parsed["field_types"]["InventoryItem"]["item_quantity"], "Number")
            elif case_id == "D04":
                self.assertEqual(parsed["field_types"]["ItemEdit"]["input_item_price"], "Number")
            elif case_id == "H01":
                self.assertIn("SelectedItemSummary", parsed["predicate_names"])

    def test_vsa_cell_manifest_provenance_survives_replay_artifact_path(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture_manifest = root / "fixtures.json"
            cell_manifest = root / "cells.json"
            output = root / "run"
            fixture = next(case for case in MANIFEST["cases"] if case["id"] == "D03")
            fixture_manifest.write_text(json.dumps({"cases": [fixture]}))
            cell_manifest.write_text(json.dumps({
                "repeat_count": 1,
                "cells": [{"cell_id": "cached", "fixture_id": "D03", "role": "cached regression"}],
            }))
            expected_manifest_hash = hashlib.sha256(cell_manifest.read_bytes()).hexdigest()
            replay_path = output / "vsa_cases" / "cached" / "repeat_1.json"
            replay_path.parent.mkdir(parents=True)
            replay_path.write_text(json.dumps({
                "cell_id": "cached", "fixture_id": "D03",
                "pair_observations_equal": False, "replays": [],
            }))
            with patch("harness.granularity_m6_vsa._redirect_embedding_cache", return_value="unused"):
                report = run_vsa_development_arm(
                    str(output), fixture_manifest_path=fixture_manifest,
                    cell_manifest_path=cell_manifest,
                )
        self.assertEqual(report["cell_manifest_path"], str(cell_manifest.resolve()))
        self.assertEqual(
            report["cell_manifest_sha256"],
            expected_manifest_hash,
        )
        self.assertNotEqual(report["cell_manifest_path"], report["cases"][0]["artifact_path"])


if __name__ == "__main__":
    unittest.main()

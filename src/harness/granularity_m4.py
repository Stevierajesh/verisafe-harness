"""Build and validate the public M4 development/regression fixture set."""

import json
from decimal import Decimal
from pathlib import Path

from config import PREDICATES_JSON_PATH
from granularity_analysis import analyze, deserialize_state, validate_serialized_witness
from granularity_model import (
    CONTRACTS, InventoryState, SEED_ROWS, StoredRow, authorized, delete_state,
    feasible, state_for_seed, update_state,
)
from granularity_projection import PROJECTIONS, projected_vocabulary
from granularity_manifest import build_declarative_case


ROOT = Path(__file__).resolve().parents[2]
MANIFEST_PATH = ROOT / "src" / "harness" / "data" / "granularity_m4_dev_fixtures.json"
MANIFEST = json.loads(MANIFEST_PATH.read_text())
BASE_VOCABULARY = json.loads(Path(PREDICATES_JSON_PATH).read_text())


def _equalized_delete_pair():
    rows = tuple(StoredRow(row.item_id, row.name, Decimal("20.00"), 5)
                 for row in SEED_ROWS)
    return tuple(InventoryState(
        selected_item_id=next(row.item_id for row in rows if row.name == name),
        rows=rows, confirmation_accepted=True,
    ) for name in ("Widget", "Sprocket"))


def _synthetic_price_vocabulary():
    vocabulary = json.loads(json.dumps(BASE_VOCABULARY))
    vocabulary["SyntheticExactPrice"] = {
        "description": "Synthetic duplicate exact pending-price observation for H03 only.",
        "variables": [{"name": "input_item_price", "type": "Number"}],
    }
    return vocabulary


def build_fixture(case, *, return_metadata=False):
    domain_metadata = None
    if isinstance(case.get("contract"), dict):
        _case_id, contract, states, _projection, domain_metadata = build_declarative_case(case)
    else:
        contract = CONTRACTS[case["contract"]]
        recipe = case["recipe"]
        if recipe == "gadget_stock_1_5":
            states = tuple(state_for_seed("Gadget", quantity=q) for q in (1, 5))
        elif recipe == "gadget_pending_price_12_50_15_00":
            states = tuple(update_state("Gadget", price, pending_quantity=5)
                           for price in (Decimal("12.50"), Decimal("15.00")))
        elif recipe == "equalized_delete_target_pair":
            states = _equalized_delete_pair()
        elif recipe == "delete_with_infeasible_false_confirmation":
            states = (
                delete_state("Sprocket", confirmation=True),
                delete_state("Widget", confirmation=True),
                delete_state("Sprocket", confirmation=False),
            )
        elif recipe == "joint_price_stock_pair":
            states = (
                update_state("Gadget", Decimal("15.00"), stored_quantity=1),
                update_state("Gadget", Decimal("12.50"), stored_quantity=3),
            )
        else:
            raise ValueError(f"unknown M4 state recipe {recipe!r}")

    if case.get("vocabulary") == "synthetic_exact_price":
        vocabulary = _synthetic_price_vocabulary()
    else:
        vocabulary = BASE_VOCABULARY
    vocabulary = projected_vocabulary(vocabulary, case["projection"])
    if domain_metadata is None:
        candidate_count = len(states)
        excluded = [
            {"state_index": index, "reason": reason}
            for index, state in enumerate(states)
            for is_feasible, reason in (feasible(state, contract),)
            if not is_feasible
        ]
        if return_metadata:
            states = tuple(state for state in states if feasible(state, contract)[0])
        domain_metadata = {
            "candidate_state_count": candidate_count,
            "feasible_state_count": len(states),
            "infeasible_state_count": len(excluded),
            "excluded_infeasible_states": excluded,
        }
    if return_metadata:
        return contract, states, vocabulary, domain_metadata
    return contract, states, vocabulary


def run_m4():
    rows = []
    for case in MANIFEST["cases"]:
        contract, states, vocabulary = build_fixture(case)
        result = analyze(contract, states, case["projection"],
                         case_id=case["id"], vocabulary=vocabulary)
        validation = None
        independent_labels = None
        if "counterexample" in result:
            validation = validate_serialized_witness(
                result, contract, states, projection_id=case["projection"],
            )
            witness = result["counterexample"]
            witness_states = (
                deserialize_state(witness["state_1"]),
                deserialize_state(witness["state_2"]),
            )
            independent_labels = [authorized(state, contract) for state in witness_states]
        feasible_count = sum(feasible(state, contract)[0] for state in states)
        row = {
            "case_id": case["id"], "split": "development/regression",
            "summary": case["summary"], "expected": case["expected"],
            "actual": result["status"], "match": result["status"] == case["expected"],
            "projection_id": case["projection"], "candidate_state_count": len(states),
            "projection_events": list(PROJECTIONS[case["projection"]]["events"]),
            "inventory_item_report_updates": sum(
                event in ("openItem", "commit") for event in PROJECTIONS[case["projection"]]["events"]
            ) if contract.operation in ("sell_one", "delete") else int("commit" in PROJECTIONS[case["projection"]]["events"]),
            "feasible_state_count_recomputed": feasible_count,
            "infeasible_state_count_recomputed": len(states) - feasible_count,
            "adequate_coarse_case": result["status"] == "adequate" and case["projection"] != "full",
            "incorrectly_flagged_adequate_coarse": (
                case["expected"] == "adequate" and case["projection"] != "full"
                and result["status"] == "insufficient"
            ),
            "counterexample_revalidation": validation,
            "counterexample_labels_recomputed": independent_labels,
            "app_reachability_checked": False,
            "result": result,
        }
        rows.append(row)

    expected = [row["expected"] for row in rows]
    predicted = [row["actual"] for row in rows]
    labels = ("adequate", "insufficient", "unknown")
    matrix = {truth: {prediction: sum(t == truth and p == prediction
                                      for t, p in zip(expected, predicted))
                      for prediction in labels} for truth in labels}
    witnesses = [row for row in rows if row["actual"] == "insufficient"]
    summary = {
        "case_count": len(rows), "expected_matches": sum(row["match"] for row in rows),
        "confusion_matrix": matrix,
        "insufficient_witness_count": len(witnesses),
        "reference_model_revalidated_witness_count": sum(
            row["counterexample_revalidation"] is not None
            and row["counterexample_revalidation"]["valid"] for row in witnesses
        ),
        "adequate_coarse_case_count": sum(row["adequate_coarse_case"] for row in rows),
        "adequate_coarse_false_alarm_count": sum(
            row["incorrectly_flagged_adequate_coarse"] for row in rows
        ),
        "all_expected_results_match": all(row["match"] for row in rows),
    }
    return {
        "artifact_version": "step6-m4-results-v1",
        "partition": "public development and known regression fixtures only",
        "held_out_evaluation_accessed": False,
        "manifest_path": str(MANIFEST_PATH.relative_to(ROOT)),
        "summary": summary,
        "cases": rows,
    }

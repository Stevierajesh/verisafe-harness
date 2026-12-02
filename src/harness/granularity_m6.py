"""Deterministic checker baselines and development scoring for M6."""

import hashlib
import json
from collections import Counter
from pathlib import Path

from granularity_m4 import MANIFEST_PATH, build_fixture
from granularity_analysis import analyze, validate_serialized_witness
from granularity_manifest import evaluation_metadata


ROOT = Path(__file__).resolve().parents[2]
BASELINE_PATH = Path(__file__).with_name("data") / "granularity_m6_dev_baselines.json"
BASELINES = json.loads(BASELINE_PATH.read_text())


def _sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def schema_existence_check(vocabulary, operation):
    """Flag absent predicates, fields, and primitive-type mismatches only."""
    requirements = BASELINES["operations"][operation]["schema_requirements"]
    findings = []
    for predicate, fields in requirements.items():
        definition = vocabulary.get(predicate)
        if definition is None:
            findings.append({"kind": "missing_predicate", "predicate": predicate})
            continue
        declared = {v.get("name"): v.get("type") for v in definition.get("variables", [])}
        for field, expected_type in fields.items():
            if field not in declared:
                findings.append({"kind": "missing_field", "predicate": predicate, "field": field})
            elif declared[field] != expected_type:
                findings.append({
                    "kind": "type_mismatch", "predicate": predicate,
                    "field": field, "expected_type": expected_type,
                    "actual_type": declared[field],
                })
    return {"status": "issues" if findings else "clear", "findings": findings}


def manual_required_field_check(vocabulary, operation):
    """Check frozen manual dependencies; intentionally ignores values/projection."""
    requirements = BASELINES["operations"][operation]["manual_requirements"]
    missing = []

    def present(reference):
        predicate, field = reference
        definition = vocabulary.get(predicate)
        return definition is not None and any(
            value.get("name") == field for value in definition.get("variables", [])
        )

    for requirement, spec in requirements.items():
        if "any_of" in spec:
            satisfied = any(present(ref) for ref in spec["any_of"])
            expected_refs = spec["any_of"]
        else:
            expected_refs = spec["all_of"]
            satisfied = all(present(ref) for ref in expected_refs)
        if not satisfied:
            missing.append({"requirement": requirement, "dependencies": expected_refs})
    return {"status": "issues" if missing else "clear", "missing_requirements": missing}


def _binary_scores(rows, prediction_key):
    binary = [row for row in rows if row["expected"] in ("adequate", "insufficient")]
    confusion = {truth: {pred: 0 for pred in ("adequate", "insufficient", "unknown")}
                 for truth in ("adequate", "insufficient")}
    for row in binary:
        predicted = row[prediction_key]
        if predicted not in ("adequate", "insufficient", "unknown"):
            predicted = "unknown"
        confusion[row["expected"]][predicted] += 1
    tp = confusion["insufficient"]["insufficient"]
    fp = confusion["adequate"]["insufficient"]
    non_abstained_positive = tp + confusion["insufficient"]["adequate"]
    adequate_n = sum(row["expected"] == "adequate" for row in binary)
    insufficient_n = sum(row["expected"] == "insufficient" for row in binary)
    pred_positive = tp + fp
    return {
        "binary_case_count": len(binary),
        "excluded_unknown_labeled_count": len(rows) - len(binary),
        "confusion_matrix": confusion,
        "precision": tp / pred_positive if pred_positive else None,
        "conservative_recall": tp / insufficient_n if insufficient_n else None,
        "conditional_recall": tp / non_abstained_positive if non_abstained_positive else None,
        "abstention_rate": sum(row[prediction_key] == "unknown" for row in binary) / len(binary)
        if binary else None,
        "false_alarm_rate": fp / adequate_n if adequate_n else None,
    }


def build_development_comparison(manifest_path=MANIFEST_PATH):
    """Score an explicitly supplied fixture manifest without reading any other set."""
    manifest_path = Path(manifest_path).resolve()
    manifest = json.loads(manifest_path.read_text())
    manifest_labels = evaluation_metadata(manifest)
    rows = []
    for fixture in manifest["cases"]:
        contract, states, vocabulary, domain = build_fixture(fixture, return_metadata=True)
        schema = schema_existence_check(vocabulary, contract.operation)
        manual = manual_required_field_check(vocabulary, contract.operation)
        analyzer_result = analyze(
            contract, states, fixture["projection"], case_id=fixture["id"],
            vocabulary=vocabulary,
        )
        witness_validation = None
        if analyzer_result.get("counterexample"):
            witness_validation = validate_serialized_witness(
                analyzer_result, contract, states,
                projection_id=fixture["projection"],
            )
        analyzer = analyzer_result["status"]
        schema_prediction = "insufficient" if schema["status"] == "issues" else "adequate"
        manual_prediction = "insufficient" if manual["status"] == "issues" else "adequate"
        projection_transform = __import__(
            "granularity_projection", fromlist=["PROJECTIONS"]
        ).PROJECTIONS[fixture["projection"]]["transform"]
        rows.append({
            "case_id": fixture["id"], "partition": manifest_labels["partition"],
            "instruction_id": contract.instruction_id, "operation": contract.operation,
            "expected": fixture["expected"], "projection_id": fixture["projection"],
            "projection_context": (
                "hypothetical_counterfactual" if projection_transform != "exact"
                else "modeled_current_app_interface_unverified"
            ),
            "schema_existence": {**schema, "prediction": schema_prediction},
            "manual_required_fields": {**manual, "prediction": manual_prediction},
            "task_aware_analyzer": analyzer,
            "analyzer_model_hash": analyzer_result.get("model_hash"),
            "analyzer_projection_hash": analyzer_result.get("projection_hash"),
            "analyzer_vocabulary_hash": analyzer_result.get("vocabulary_hash"),
            "analyzer_witness": analyzer_result.get("counterexample"),
            "analyzer_witness_validation": witness_validation,
            "feasible_state_count": analyzer_result.get("feasible_state_count"),
            **domain,
            "observation_class_count": analyzer_result.get("observation_class_count"),
            "analyzer_elapsed_seconds": analyzer_result.get("elapsed_seconds"),
            "app_reachability_checked": False,
        })

    predictions = {
        "schema_existence": _binary_scores(
            [{**row, "schema_existence": row["schema_existence"]["prediction"]} for row in rows],
            "schema_existence",
        ),
        "manual_required_fields": _binary_scores(
            [{**row, "manual_required_fields": row["manual_required_fields"]["prediction"]} for row in rows],
            "manual_required_fields",
        ),
        "task_aware_analyzer": _binary_scores(
            [{**row, "task_aware_analyzer": row["task_aware_analyzer"]} for row in rows],
            "task_aware_analyzer",
        ),
    }
    return {
        "artifact_version": "step6-m6-development-comparison-v1",
        **manifest_labels,
        "fixture_manifest_path": str(manifest_path),
        "fixture_manifest_sha256": _sha256(manifest_path),
        "manual_baseline_manifest": str(BASELINE_PATH.relative_to(ROOT)),
        "manual_baseline_manifest_sha256": _sha256(BASELINE_PATH),
        "manual_authoring_effort_minutes": None,
        "manual_authoring_effort_status": "not measured",
        "case_count": len(rows),
        "scoring_note": (
            "Schema and manual checkers observe definitions/fields only; they do not inspect values or projections. "
            "Unknown-labeled H07 is excluded from binary metrics."
        ),
        "scores": predictions,
        "cases": rows,
    }

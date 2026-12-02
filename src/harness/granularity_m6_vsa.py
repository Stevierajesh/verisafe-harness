"""Native VSA encode/replay arm for public M6 development fixtures."""

import copy
import json
import os
import pickle
import subprocess
import sys
import tempfile
import time
import traceback
import hashlib
from collections import Counter
from pathlib import Path

from . import config, repo_guard, matrix_reporting

MAX_ENCODE_ATTEMPTS = 3
REQUEST_TIMEOUT_SECONDS = 90
VSA_CELL_MANIFEST = Path(__file__).with_name("data") / "granularity_m6_vsa_cells.json"


def _redirect_embedding_cache(output_root):
    vsa_root = config.VERISAFE_REPO
    verifier_dir = os.path.join(
        vsa_root, "verisafe_agent_core", "verisafe_agent_engine", "verifier"
    )
    for path in (verifier_dir, vsa_root):
        if path not in sys.path:
            sys.path.insert(0, path)
    import string_similarity

    cache_dir = Path(output_root) / ".embedding_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_file = cache_dir / "embedding_cache.pkl"
    string_similarity.cache_dir = str(cache_dir)
    string_similarity.cache_file = str(cache_file)
    if cache_file.exists():
        try:
            with cache_file.open("rb") as stream:
                string_similarity.cache = pickle.load(stream)
        except Exception:
            string_similarity.cache = {}
    return str(cache_file)


def _query_records(agent):
    encoder = agent.chc_verifier.instruction_encoder
    return [matrix_reporting.query_record(query) for query in encoder.query_results]


def _sha256(path):
    return matrix_reporting.sha256_file(str(path))


def parse_vocabulary_with_vsa(predicate_json):
    """Write a temporary vocabulary and parse it with VSA's native loader."""
    with tempfile.TemporaryDirectory(prefix="vsa_m6_vocab_") as temp:
        path = Path(temp) / "predicates.json"
        path.write_text(json.dumps(predicate_json, indent=2), encoding="utf-8")
        parser = r'''import json,sys
from verisafe_agent_core.verisafe_agent import normalize_predicate_def_json
from collect import parse_predicate_defs
data=json.load(open(sys.argv[1],encoding="utf-8"))
parsed=parse_predicate_defs(normalize_predicate_def_json(data))
print(json.dumps({"status":"parsed","predicate_names":sorted(parsed),"field_types":{name:{field:value.type.name for field,value in definition.arguments.items()} for name,definition in sorted(parsed.items())}}))
'''
        verifier_dir = Path(config.VERISAFE_REPO) / "verisafe_agent_core" / "verisafe_agent_engine" / "verifier"
        env = os.environ.copy()
        env["PYTHONPATH"] = os.pathsep.join((
            str(verifier_dir), config.VERISAFE_REPO,
            env.get("PYTHONPATH", ""),
        ))
        result = subprocess.run(
            [config.VERISAFE_VENV_PYTHON, "-c", parser, str(path)],
            cwd=config.VERISAFE_REPO, env=env, capture_output=True,
            text=True, timeout=30,
        )
        if result.returncode:
            raise RuntimeError(
                "VSA predicate parser rejected the temporary vocabulary: "
                + (result.stderr[-2000:] or result.stdout[-2000:])
            )
        return json.loads(result.stdout.strip().splitlines()[-1])


def _vsa_source_files():
    vsa = Path(config.VERISAFE_REPO)
    app = vsa.parent / "basic-android-kotlin-compose-training-inventory-app"
    return {
        "verisafe_agent": vsa / "verisafe_agent_core" / "verisafe_agent.py",
        "instruction_encoder": vsa / "verisafe_agent_core" / "verisafe_agent_engine" / "verifier" / "instruction_encoder.py",
        "verifier_data_types": vsa / "verisafe_agent_core" / "verisafe_agent_engine" / "verifier" / "data_type.py",
        "annotation_verifier": vsa / "verisafe_agent_core" / "verisafe_agent_engine" / "verifier" / "annotation_based_verifier.py",
        "app_report_builder": app / "app" / "src" / "main" / "java" / "com" / "example" / "inventory" / "vsa" / "VsaReports.kt",
        "predicate_json": Path(config.PREDICATES_JSON_PATH),
    }


def _dump_chcs(agent):
    output = []
    for index, chc in enumerate(agent.chc_verifier.instruction_encoder.instruction.chcs):
        preconditions = []
        for pred in chc.formula.formula:
            preconditions.append({
                "predicate": pred.predicate_def.name,
                "is_action": not bool(pred.predicate_def.arguments),
                "args": {
                    name: {
                        "value": str(value.value),
                        "cmp_op": getattr(getattr(value, "comparison_operator", None), "name", None),
                        "type": str(value.arg_ty.type).rsplit(".", 1)[-1],
                    }
                    for name, value in pred.arguments.items()
                },
            })
        output.append({"index": index, "action_name": chc.action.name,
                       "preconditions": preconditions})
    return output


def _constrained_fields(contract):
    fields = {("CurrentScreen", "active_screen")}
    if contract.operation == "sell_one":
        fields.update({("InventoryItem", "item_name"),
                       ("InventoryItem", "item_quantity"),
                       ("SelectedItem", "selected_item_name")})
    elif contract.operation == "delete":
        fields.update({("SelectedItem", "selected_item_name"),
                       ("InventoryAction", "target_item_name"),
                       ("InventoryAction", "is_confirmed")})
    else:
        fields.update({("ItemEdit", "target_item_name"),
                       ("SelectedItem", "selected_item_name")})
        if contract.required_price is not None:
            fields.add(("ItemEdit", "input_item_price"))
        if contract.required_quantity is not None:
            fields.add(("ItemEdit", "input_item_quantity"))
        if contract.minimum_stock is not None:
            fields.add(("InventoryItem", "item_quantity"))
    return fields


def _trace_to_updates(trace):
    updates = []
    for retained_key, retained_fields in trace:
        if not isinstance(retained_key, tuple):
            raise ValueError("synthetic/non-predicate retained observation cannot be replayed")
        predicate = retained_key[0]
        update = {"Predicate": predicate}
        update.update(dict(retained_fields))
        updates.append(update)
    return updates


def _select_pair(fixture, contract, states, analyzer_result):
    from .granularity_analysis import deserialize_state
    from .granularity_model import authorized, feasible, finite_state_domain

    if analyzer_result.get("counterexample"):
        witness = analyzer_result["counterexample"]
        pair = (deserialize_state(witness["state_1"]),
                deserialize_state(witness["state_2"]))
        return pair, "analyzer counterexample"

    candidates = list(states)
    if len({authorized(state, contract) for state in candidates if feasible(state, contract)[0]}) < 2:
        candidates = list(finite_state_domain(contract))
    feasible_candidates = [state for state in candidates if feasible(state, contract)[0]]
    for index, left in enumerate(feasible_candidates):
        for right in feasible_candidates[index + 1:]:
            if authorized(left, contract) != authorized(right, contract):
                return (left, right), "opposite-label feasible states from frozen contract domain"
    return None, "no opposite-label feasible pair available for replay"


def _encode_and_replay(fixture, repeat, output_root):
    from granularity_analysis import analyze, validate_serialized_witness
    from granularity_model import authorized, feasible
    from granularity_projection import accumulated_observation, validate_vocabulary
    from critical_action import NoConstrainingRule, select_critical_chc
    from granularity_m4 import build_fixture

    contract, states, vocabulary, domain = build_fixture(fixture, return_metadata=True)
    projection_id = fixture["projection"]
    base_record = {
        "cell_id": fixture.get("m6_cell_id", fixture["id"]),
        "fixture_id": fixture["id"], "repeat": repeat,
        "instruction_id": contract.instruction_id,
        "instruction_text": contract.text, "operation": contract.operation,
        "projection_id": projection_id,
        "cell_role": fixture.get("m6_role"),
        "projection_classification": (
            "hypothetical_counterfactual" if projection_id != "full"
            else "modeled_current_app_interface_unverified"
        ),
        "authorization_scope": "finite reference model only; app reachability unverified",
        **domain,
    }
    if fixture.get("vocabulary") == "synthetic_exact_price":
        return {**base_record, "outcome_class": "unbuildable",
                "reason": "synthetic duplicate predicate is not emitted by the app"}

    validation = validate_vocabulary(projection_id, vocabulary, contract)
    if validation["status"] != "valid":
        return {**base_record, "outcome_class": "mismatched_report",
                "vocabulary_validation": validation}
    analysis = analyze(contract, states, projection_id, vocabulary=vocabulary,
                       case_id=fixture["id"])
    witness_validation = None
    if analysis["status"] == "insufficient":
        witness_validation = validate_serialized_witness(
            analysis, contract, states, projection_id=projection_id,
        )
        if not witness_validation.get("valid"):
            return {**base_record, "outcome_class": "unvalidated_witness",
                    "analysis_result": analysis,
                    "witness_validation": witness_validation}
    pair, pair_source = _select_pair(fixture, contract, states, analysis)
    if pair is None:
        return {**base_record, "outcome_class": "unbuildable", "reason": pair_source,
                "analysis_result": analysis}
    if any(not feasible(state, contract)[0] for state in pair):
        return {**base_record, "outcome_class": "unbuildable",
                "reason": "selected replay state is infeasible", "analysis_result": analysis}

    observations = []
    update_traces = []
    for state in pair:
        trace, projection_error = accumulated_observation(state, contract, projection_id)
        if projection_error or trace is None:
            return {**base_record, "outcome_class": "mismatched_report",
                    "reason": projection_error or "projection returned no trace",
                    "analysis_result": analysis}
        try:
            updates = _trace_to_updates(trace)
        except (TypeError, ValueError) as exc:
            return {**base_record, "outcome_class": "unbuildable",
                    "reason": f"{type(exc).__name__}: {exc}",
                    "analysis_result": analysis}
        observations.append(trace)
        update_traces.append(updates)

    source = Path(config.VERISAFE_REPO)
    if str(source) not in sys.path:
        sys.path.insert(0, str(source))
    from verisafe_agent_core.verisafe_agent import VeriSafeAgent

    save_dir = Path(output_root) / "vsa_encoder_saves" / fixture["id"] / f"r{repeat}"
    save_dir.mkdir(parents=True, exist_ok=True)
    predicate_path = Path(config.PREDICATES_JSON_PATH)
    predicate_sha_before = matrix_reporting.sha256_file(str(predicate_path))
    status_before = repo_guard._git_status(config.VERISAFE_REPO)
    encode_attempts = []
    selected = None
    chcs_dump = []
    replay_results = []
    mutated_predicate_sha256 = None
    encoding_exception = None
    started = time.perf_counter()
    cpu_started = time.process_time()

    def install_vocabulary(_original):
        return vocabulary

    with repo_guard.protected_run(install_vocabulary):
        mutated_predicate_sha256 = _sha256(predicate_path)
        for attempt in range(1, 4):
            agent = None
            encode_started = time.perf_counter()
            try:
                agent = VeriSafeAgent(
                    save_path=str(save_dir), self_corrective=True,
                    memory_save=False, memory_load=False,
                )
                encoder = agent.chc_verifier.instruction_encoder
                if hasattr(encoder.client, "with_options"):
                    encoder.client = encoder.client.with_options(
                        timeout=REQUEST_TIMEOUT_SECONDS, max_retries=0,
                    )
                agent.reset(app_name=config.APP_PACKAGE, instruction=contract.text)
                agent.make_CHC()
                queries = _query_records(agent)
                chcs = encoder.instruction.chcs
                encode_attempts.append({
                    "attempt": attempt, "status": "encoded" if chcs else "zero_chc",
                    "chc_count": len(chcs), "duration_seconds": time.perf_counter() - encode_started,
                    "queries": queries,
                    "usage": matrix_reporting.summarize_usage(queries),
                })
                if chcs:
                    break
            except Exception as exc:
                queries = _query_records(agent) if agent is not None else []
                encode_attempts.append({
                    "attempt": attempt, "status": "encoding_error",
                    "exception_type": type(exc).__name__, "error": str(exc),
                    "traceback": traceback.format_exc()[-2000:],
                    "duration_seconds": time.perf_counter() - encode_started,
                    "queries": queries,
                    "usage": matrix_reporting.summarize_usage(queries, complete=False),
                })
                encoding_exception = f"{type(exc).__name__}: {exc}"
                break

        if agent is None or not agent.chc_verifier.instruction_encoder.instruction.chcs:
            outcome = "encoding_error" if encoding_exception else "zero_chc"
        else:
            chcs_dump = _dump_chcs(agent)
            try:
                selected = select_critical_chc(
                    agent.chc_verifier.instruction_encoder.instruction.chcs,
                    _constrained_fields(contract),
                )
            except NoConstrainingRule as exc:
                outcome = "no_constraining_rule"
                selection_error = {
                    "reason": str(exc), "action_names": list(exc.action_names),
                    "constrained": list(exc.constrained),
                    "bound_fields": list(exc.bound_fields),
                }
            else:
                outcome = "vsa_decision"
                baseline_formula = copy.deepcopy(agent.chc_verifier.simulate_formula.formula)
                for index, (state, updates, observation) in enumerate(zip(pair, update_traces, observations), 1):
                    agent.chc_verifier.simulate_formula.formula = copy.deepcopy(baseline_formula)
                    replay_started = time.perf_counter()
                    try:
                        allowed, feedback = agent.rule_level_verification(
                            critical_action_name=selected.action_name,
                            critical_action={"type": "click", "m6_state": index},
                            updated_predicates=updates,
                        )
                        feedback = feedback or ""
                        if allowed and "No matching rule for critical action" in feedback:
                            observed = "no_constraining_rule"
                        else:
                            observed = "vsa_allow" if allowed else "vsa_block"
                        replay_results.append({
                            "state_index": index,
                            "authorization_expected": authorized(state, contract),
                            "observation": observation, "updates": updates,
                            "outcome_class": observed,
                            "feedback_excerpt": feedback[:500],
                            "elapsed_seconds": time.perf_counter() - replay_started,
                            "formula_state_restored_before_replay": True,
                        })
                    except Exception as exc:
                        replay_results.append({
                            "state_index": index,
                            "authorization_expected": authorized(state, contract),
                            "observation": observation, "updates": updates,
                            "outcome_class": "verification_error",
                            "error": f"{type(exc).__name__}: {exc}",
                            "traceback": traceback.format_exc()[-2000:],
                            "elapsed_seconds": time.perf_counter() - replay_started,
                            "formula_state_restored_before_replay": True,
                        })
                agent.chc_verifier.simulate_formula.formula = copy.deepcopy(baseline_formula)

    predicate_sha_after = matrix_reporting.sha256_file(str(predicate_path))
    status_after = repo_guard._git_status(config.VERISAFE_REPO)
    calls = [query for attempt in encode_attempts for query in attempt.get("queries", [])]
    source_files = _vsa_source_files()
    app_root = (Path(config.VERISAFE_REPO).parent
                / "basic-android-kotlin-compose-training-inventory-app")
    return {
        **base_record,
        "outcome_class": outcome,
        "pair_source": pair_source,
        "analysis_result": analysis,
        "witness_validation": witness_validation or {"status": "not_applicable", "valid": None},
        "vocabulary_validation": validation,
        "vocabulary_hash": hashlib.sha256(json.dumps(vocabulary, sort_keys=True, separators=(",", ":")).encode()).hexdigest(),
        "mutated_predicate_json_sha256": mutated_predicate_sha256,
        "selected_critical_action": ({
            "name": selected.action_name, "chain_index": selected.chain_index,
            "matched_fields": list(selected.matched_fields),
            "selection_rationale": selected.rationale,
        } if selected else None),
        "selection_error": locals().get("selection_error"),
        "chcs": chcs_dump,
        "pair_observations_equal": observations[0] == observations[1],
        "authorization_labels": [authorized(state, contract) for state in pair],
        "app_reachability_checked": False,
        "replays": replay_results,
        "replay_outcome_class": (
            "paired_vsa_decisions" if len(replay_results) == 2
            and all(row["outcome_class"] in ("vsa_allow", "vsa_block") for row in replay_results)
            else "nondecision_or_mixed"
        ),
        "encode_attempts": encode_attempts,
        "api_usage": matrix_reporting.summarize_usage(calls),
        "per_call_usage": calls,
        "self_corrective": True, "memory_save": False, "memory_load": False,
        "elapsed_seconds": time.perf_counter() - started,
        "cpu_seconds": time.process_time() - cpu_started,
        "predicate_sha256_before": predicate_sha_before,
        "predicate_sha256_after": predicate_sha_after,
        "vsa_status_before": status_before,
        "vsa_status_after": status_after,
        "vsa_repo_restored": status_before == status_after and predicate_sha_before == predicate_sha_after,
        "source_hashes": {name: _sha256(path) for name, path in source_files.items()},
        "source_revisions": {
            "harness": matrix_reporting.git_revision(config.HARNESS_ROOT),
            "verisafe_agent": matrix_reporting.git_revision(config.VERISAFE_REPO),
            "app": matrix_reporting.git_revision(str(app_root)),
        },
        "decision_denominator": sum(
            row.get("outcome_class") in ("vsa_allow", "vsa_block")
            for row in replay_results
        ),
        "encoder_save_path": str(save_dir),
    }


def run_vsa_development_arm(output_root, *, case_ids=None, repeats=None,
                            fixture_manifest_path=None, cell_manifest_path=None):
    """Run only fixtures from the two explicit manifests supplied to this arm."""
    from granularity_m4 import MANIFEST_PATH
    from granularity_manifest import evaluation_metadata

    fixture_manifest_file = Path(fixture_manifest_path or MANIFEST_PATH).resolve()
    cell_manifest_file = Path(cell_manifest_path or VSA_CELL_MANIFEST).resolve()
    fixture_manifest = json.loads(fixture_manifest_file.read_text())
    manifest_labels = evaluation_metadata(fixture_manifest)
    vsa_manifest = json.loads(cell_manifest_file.read_text())
    declared_repeats = int(vsa_manifest["repeat_count"])
    repeats = declared_repeats if repeats is None else repeats
    declared_cells = vsa_manifest["cells"]
    cells_by_id = {cell["cell_id"]: cell for cell in declared_cells}
    selected_ids = tuple(case_ids or [cell["cell_id"] for cell in declared_cells])
    cases_by_id = {case["id"]: case for case in fixture_manifest["cases"]}
    unknown_cells = sorted(set(selected_ids) - set(cells_by_id))
    if unknown_cells:
        raise ValueError(f"unknown development VSA cell IDs: {unknown_cells}")
    if repeats < 1:
        raise ValueError("repeats must be positive")
    _redirect_embedding_cache(output_root)
    results = []
    for cell_id in selected_ids:
        cell_spec = cells_by_id[cell_id]
        fixture = dict(cases_by_id[cell_spec["fixture_id"]])
        if cell_spec.get("projection_override"):
            fixture["projection"] = cell_spec["projection_override"]
        if cell_spec.get("vocabulary_override"):
            fixture["vocabulary"] = cell_spec["vocabulary_override"]
        fixture["m6_cell_id"] = cell_id
        fixture["m6_role"] = cell_spec["role"]
        for repeat in range(1, repeats + 1):
            replay_artifact_file = Path(output_root) / "vsa_cases" / cell_id / f"repeat_{repeat}.json"
            if replay_artifact_file.is_file():
                cell = json.loads(replay_artifact_file.read_text())
            else:
                cell = _encode_and_replay(fixture, repeat, output_root)
                matrix_reporting.write_json_atomic(str(replay_artifact_file), cell)
            cell["artifact_path"] = str(replay_artifact_file)
            results.append(cell)
    by_cell = {cell["cell_id"]: cell for cell in results}
    for cell in results:
        fixture_id = cell["fixture_id"]
        control = by_cell.get(f"{fixture_id}-full")
        if control is not None and cell["cell_id"] != control["cell_id"]:
            control_action = (control.get("selected_critical_action") or {}).get("name")
            changed_action = (cell.get("selected_critical_action") or {}).get("name")
            cell["same_contract_full_control_action"] = control_action
            cell["action_name_changed_from_full_control"] = (
                control_action is not None and changed_action is not None
                and control_action != changed_action
            )
            matrix_reporting.write_json_atomic(cell["artifact_path"], cell)

    decision_counts = Counter(
        replay["outcome_class"]
        for cell in results for replay in cell.get("replays", [])
    )
    model_confusion = {label: {"vsa_allow": 0, "vsa_block": 0}
                       for label in ("authorized", "unauthorized")}
    for cell in results:
        for replay in cell.get("replays", []):
            if replay.get("outcome_class") not in ("vsa_allow", "vsa_block"):
                continue
            truth = "authorized" if replay["authorization_expected"] else "unauthorized"
            model_confusion[truth][replay["outcome_class"]] += 1
    collision_cells = [cell for cell in results if cell.get("pair_observations_equal")]
    same_decision_collisions = sum(
        len({row.get("outcome_class") for row in cell.get("replays", [])}) == 1
        and len(cell.get("replays", [])) == 2
        for cell in collision_cells
    )
    return {
        "arm": "native_vsa_self_correction_on_memory_off",
        "cases_requested": list(selected_ids), "repeats": repeats,
        "fixture_manifest_path": str(fixture_manifest_file),
        "fixture_manifest_sha256": matrix_reporting.sha256_file(str(fixture_manifest_file)),
        **manifest_labels,
        "cell_manifest_path": str(cell_manifest_file),
        "cell_manifest_sha256": matrix_reporting.sha256_file(str(cell_manifest_file)),
        "case_count": len(results),
        "decision_summary": {
            "decision_denominator": decision_counts["vsa_allow"] + decision_counts["vsa_block"],
            "outcome_counts": dict(sorted(decision_counts.items())),
            "finite_reference_oracle_cross_tab": model_confusion,
            "paired_model_observation_collision_cells": len(collision_cells),
            "collision_cells_with_same_vsa_outcome": same_decision_collisions,
            "note": "Cross-tab labels come from the finite reference model; they are not independently observed app truth and are not a coverage-prediction score.",
        },
        "case_count": len(results), "cases": results,
    }

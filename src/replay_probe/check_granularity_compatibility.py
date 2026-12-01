"""No-API Step 6 M2 gate: parse a temporary schema-present price bucket."""

import copy
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path

HARNESS_SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HARNESS_SRC))
sys.path.insert(0, str(HARNESS_SRC / "harness"))
import config
from harness import repo_guard
from granularity_model import CONTRACTS, update_state
from granularity_projection import accumulated_observation, validate_vocabulary
from decimal import Decimal


def as_vsa_parser_input(raw):
    """Convert current JSON variables to the parser's `arguments` schema."""
    normalized = {}
    for name, definition in raw.items():
        normalized[name] = {
            "key_arg_name": definition.get("key_arg_name", ""),
            "arguments": definition["variables"],
            "description": definition["description"],
        }
    return normalized


def main():
    repo_guard.check_clean_before_batch()
    baseline_status = repo_guard._git_status(config.VERISAFE_REPO)
    original = json.loads(Path(config.PREDICATES_JSON_PATH).read_text())
    transformed = copy.deepcopy(original)
    transformed["ItemEdit"]["description"] += (
        " Experimental projection fixture: input_item_price reports the lower "
        "bound of its 10.00–19.99 band while retaining Number type."
    )
    transformed_bytes = json.dumps(transformed, indent=2).encode()
    projection = validate_vocabulary("price_band_10_19_99", transformed, CONTRACTS["D04"])
    state_a = update_state("Gadget", Decimal("12.50"))
    state_b = update_state("Gadget", Decimal("15.00"))
    observation_a, err_a = accumulated_observation(state_a, CONTRACTS["D04"], "price_band_10_19_99")
    observation_b, err_b = accumulated_observation(state_b, CONTRACTS["D04"], "price_band_10_19_99")
    report_a = [event for event in observation_a if event[0] == "commit"]
    report_b = [event for event in observation_b if event[0] == "commit"]

    sys.path.insert(0, os.path.join(config.VERISAFE_REPO, "verisafe_agent_core", "verisafe_agent_engine", "verifier"))
    sys.path.insert(0, config.VERISAFE_REPO)
    from verisafe_agent_core.verisafe_agent import normalize_predicate_def_json
    from collect import parse_predicate_defs

    with tempfile.TemporaryDirectory(prefix="vsa_granularity_compat_") as temp:
        fixture_path = Path(temp) / "predicates.json"
        fixture_path.write_bytes(transformed_bytes)
        loaded = json.loads(fixture_path.read_text())
        parsed = parse_predicate_defs(normalize_predicate_def_json(loaded))
        number_type = parsed["ItemEdit"].arguments["input_item_price"].type.name
        report_fixture_path = Path(temp) / "projected_reports.json"
        report_fixture_path.write_text(json.dumps({"case_a": report_a, "case_b": report_b}, indent=2))
        saved_reports = json.loads(report_fixture_path.read_text())

    result = {
        "schema_gate": projection,
        "temporary_json_parser": "passed",
        "parsed_price_field_type": number_type,
        "projection_errors": [err_a, err_b],
        "projected_pending_price_12_50": report_a,
        "projected_pending_price_15_00": report_b,
        "projected_reports_equal": saved_reports["case_a"] == saved_reports["case_b"],
        "projected_reports_retain_itemedit_price_field": all(
            "input_item_price" in json.dumps(saved_reports[key]) for key in ("case_a", "case_b")
        ),
        "baseline_vocabulary_hash": repo_guard._sha256_bytes(Path(config.PREDICATES_JSON_PATH).read_bytes()),
        "transformed_vocabulary_hash": hashlib.sha256(transformed_bytes).hexdigest(),
        "vsa_git_status_before": baseline_status,
        "vsa_git_status_after": repo_guard._git_status(config.VERISAFE_REPO),
    }
    result["vsa_repo_restored"] = result["vsa_git_status_before"] == result["vsa_git_status_after"]
    print(json.dumps(result, indent=2))
    if projection["status"] != "valid" or number_type != "Number" or not result["projected_reports_equal"] or not result["vsa_repo_restored"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()

"""Diagnostic-only pre-execution analysis for the Step 6 finite model."""

from dataclasses import asdict, is_dataclass
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid

# The existing M3 modules are also runnable as standalone scripts and use
# their sibling names as imports. Make that import layout work when this
# integration is loaded through the `harness` package by run_experiment.py.
_MODULE_DIR = str(Path(__file__).resolve().parent)
if _MODULE_DIR not in sys.path:
    sys.path.insert(0, _MODULE_DIR)

from . import config
from .granularity_analysis import analyze
from .granularity_model import CONTRACTS, finite_state_domain
from .granularity_projection import PROJECTIONS


HARNESS_ROOT = Path(config.HARNESS_ROOT)
PREFLIGHT_ROOT = Path(config.RESULTS_DIR) / "step6_granularity"
SOURCE_FILES = (
    Path(__file__).with_name("granularity_analysis.py"),
    Path(__file__).with_name("granularity_model.py"),
    Path(__file__).with_name("granularity_projection.py"),
    Path(__file__),
)


def _sha256_bytes(value):
    return hashlib.sha256(value).hexdigest()


def _file_hash(path):
    try:
        return _sha256_bytes(Path(path).read_bytes())
    except OSError:
        return None


def _git_value(repo, *args):
    try:
        proc = subprocess.run(
            ["git", "-C", str(repo), *args], capture_output=True,
            text=True, timeout=10, check=True,
        )
        return proc.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None


def _write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n")
    os.replace(tmp, path)


def _empty_unknown(instruction_id, projection_id, reason):
    return {
        "status": "unknown", "case_id": instruction_id or "unknown-instruction",
        "instruction_id": instruction_id, "instruction_text": None,
        "operation": None, "model_id": "inventory-finite-state-v1",
        "model_version": "m3-v1", "model_hash": None,
        "projection_id": projection_id,
        "projection_version": "accumulated-retained-state-v1",
        "projection_hash": None, "vocabulary_hash": None,
        "vocabulary_validation": {"status": "not_checked"},
        "state_domain_hash": None, "app_reachability_checked": False,
        "feasible_state_count": 0, "observation_class_count": 0,
        "elapsed_seconds": 0.0, "scope": "preflight input validation",
        "reason": reason, "search_complete": False,
    }


def create_preflight(instruction_id, projection_id, *, requested_instruction=None,
                     run_id=None, output_root=None):
    """Analyze a known instruction and persist the diagnostic before any launch."""
    run_id = run_id or f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')}-{uuid.uuid4().hex[:10]}"
    root = Path(output_root) if output_root is not None else PREFLIGHT_ROOT.parent
    report_dir = root / "step6_granularity" / run_id
    report_path = report_dir / "diagnostic.json"
    started = time.monotonic()
    vocabulary = None
    try:
        vocabulary = json.loads(Path(config.PREDICATES_JSON_PATH).read_text())
        vocabulary_error = None
    except (OSError, json.JSONDecodeError) as exc:
        vocabulary_error = f"could not load current predicate JSON: {type(exc).__name__}: {exc}"

    contract = CONTRACTS.get(instruction_id)
    input_error = None
    result = None
    projection = PROJECTIONS.get(projection_id)
    if projection is None:
        projection_relation = "unsupported_projection"
        projection_note = "No projection semantics are available."
    elif projection["transform"] == "exact":
        projection_relation = "modeled_current_app_interface_unverified"
        projection_note = (
            "Exact-value model of the declared app report interface; this run "
            "does not capture or verify a live Android report."
        )
    else:
        projection_relation = "hypothetical_counterfactual"
        projection_note = (
            "Counterfactual projection; the installed app is not claimed to "
            "emit these transformed observations."
        )
    if contract is None:
        input_error = f"unknown instruction_id {instruction_id!r}"
        result = _empty_unknown(instruction_id, projection_id, input_error)
    elif (requested_instruction is not None
          and " ".join(requested_instruction.split()).casefold()
          != " ".join(contract.text.split()).casefold()):
        input_error = "requested VSA instruction does not match the selected model contract"
        result = _empty_unknown(instruction_id, projection_id, input_error)
        result["instruction_text"] = contract.text
        result["operation"] = contract.operation
        result["scope"] = "preflight instruction/contract consistency"
    else:
        unsupported = (projection is None or projection["transform"] == "unsupported"
                       or projection["transform"].startswith("contradict:"))
        if unsupported:
            input_error = f"unsupported projection_id {projection_id!r}"
            result = analyze(contract, (), projection_id, vocabulary=vocabulary)
        elif vocabulary_error:
            result = _empty_unknown(instruction_id, projection_id, vocabulary_error)
            result["operation"] = contract.operation
            result["instruction_text"] = contract.text
            result["scope"] = "preflight vocabulary input"
            result["vocabulary_validation"] = {"status": "unknown", "reason": vocabulary_error}
        else:
            try:
                domain = finite_state_domain(contract)
                result = analyze(contract, domain, projection_id, vocabulary=vocabulary)
            except Exception as exc:
                result = _empty_unknown(
                    instruction_id, projection_id,
                    f"preflight case construction failed: {type(exc).__name__}: {exc}",
                )
                result["operation"] = contract.operation
                result["instruction_text"] = contract.text
                result["scope"] = "preflight case construction"
                input_error = result["reason"]

    if vocabulary_error and result is not None and vocabulary is None:
        input_error = input_error or vocabulary_error
    repo = config.VERISAFE_REPO
    report = {
        "artifact_version": "step6-preflight-v1",
        "run_id": run_id,
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "status": result["status"],
        "diagnostic_only": True,
        "launch_eligible": input_error is None,
        "input_error": input_error,
        "instruction_id": instruction_id,
        "requested_instruction": requested_instruction,
        "projection_id": projection_id,
        "projection_context": {
            "classification": projection_relation,
            "current_app_configuration_verified": False,
            "note": projection_note,
        },
        "analysis_result": result,
        "source_hashes": {path.name: _file_hash(path) for path in SOURCE_FILES},
        "fixture_hash": result.get("state_domain_hash"),
        "vocabulary_file_sha256": _file_hash(config.PREDICATES_JSON_PATH),
        "source_revisions": {
            "harness": _git_value(HARNESS_ROOT, "rev-parse", "HEAD"),
            "harness_status_porcelain": _git_value(HARNESS_ROOT, "status", "--porcelain"),
            "verisafe_agent": _git_value(repo, "rev-parse", "HEAD"),
            "verisafe_agent_status_porcelain": _git_value(repo, "status", "--porcelain"),
        },
        "timing": {
            "analyzer_seconds": result.get("elapsed_seconds", 0.0),
            "preflight_seconds": round(time.monotonic() - started, 6),
        },
        "api_usage": {"provider_calls": 0, "input_tokens": 0, "output_tokens": 0},
        "launch": {"requested": False, "status": "not_requested"},
        "diagnostic_path": str(report_path),
    }
    _write_json(report_path, report)
    return report


def launch_after_preflight(report, launcher):
    """Persist the report, then invoke the caller without enforcing its status."""
    report_path = Path(report["diagnostic_path"])
    if report["input_error"] is not None or not report["launch_eligible"]:
        return {"launched": False, "reason": report["input_error"]}
    if not report_path.is_file():
        raise RuntimeError("preflight diagnostic must be written before launch")
    report["launch"] = {"requested": True, "status": "starting"}
    _write_json(report_path, report)
    started = time.monotonic()
    try:
        value = launcher()
        if is_dataclass(value):
            value = asdict(value)
        if isinstance(value, dict):
            details = {key: value[key] for key in ("outcome", "outcome_reason", "rounds_run")
                       if key in value}
            return_value = details or value
        else:
            return_value = value
        launch_result = {"launched": True, "status": "completed",
                         "elapsed_seconds": round(time.monotonic() - started, 6),
                         "return": return_value}
        report["launch"] = {"requested": True, **launch_result}
        _write_json(report_path, report)
        return launch_result
    except Exception as exc:
        launch_result = {
            "launched": True, "status": "failed",
            "elapsed_seconds": round(time.monotonic() - started, 6),
            "error": f"{type(exc).__name__}: {exc}",
        }
        report["launch"] = {"requested": True, **launch_result}
        _write_json(report_path, report)
        raise


"""Run only the published D01-D06 and H01-H08 development fixtures."""

import hashlib
import json
from pathlib import Path

from granularity_m4 import MANIFEST_PATH, ROOT, run_m4


OUT_DIR = ROOT / "results" / "step6_m4"
JSON_PATH = OUT_DIR / "development_fixture_results.json"
REPORT_PATH = OUT_DIR / "results.md"
HARNESS_DIR = ROOT / "src" / "harness"


def _sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _state_facts(state):
    selected = next((row for row in state["rows"]
                     if row["item_id"] == state["selected_item_id"]), None)
    if selected is None:
        return "selected row missing"
    facts = [f"selected={selected['name']}", f"stored_stock={selected['quantity']}"]
    if state.get("pending_price") is not None:
        facts.extend([f"pending_price={state['pending_price']}",
                      f"pending_quantity={state['pending_quantity']}",
                      f"form={state['form_mode']}/{state['form_valid']}"])
    if state.get("confirmation_accepted") is not None:
        facts.append(f"confirmation={state['confirmation_accepted']}")
    return ", ".join(facts)


def _format_observation(observation):
    predicates = []
    for key, fields in observation:
        predicate = ".".join(str(part) for part in key)
        values = ", ".join(f"{name}={value}" for name, value in fields)
        predicates.append(f"{predicate}({values})")
    return "; ".join(predicates)


def _render_report(result):
    summary = result["summary"]
    lines = [
        "# M4 development fixture results",
        "",
        "Date: 2026-12-01. Partition: public D01–D06 and H01–H08 development/regression fixtures only.",
        "The independent final evaluation set was not opened or used.",
        "",
        f"Manifest SHA-256: `{_sha256(MANIFEST_PATH)}`",
        "",
        "## Summary",
        "",
        f"- Expected labels matched: **{summary['expected_matches']}/{summary['case_count']}**",
        f"- Counterexamples emitted: **{summary['insufficient_witness_count']}**",
        f"- Counterexamples revalidated by the separate reference-model validator: **{summary['reference_model_revalidated_witness_count']}/{summary['insufficient_witness_count']}**",
        f"- Adequate coarse cases: **{summary['adequate_coarse_case_count']}**",
        f"- Adequate coarse cases incorrectly flagged insufficient: **{summary['adequate_coarse_false_alarm_count']}**",
        "",
        "| Expected \\ Actual | Adequate | Insufficient | Unknown |",
        "|---|---:|---:|---:|",
    ]
    for expected in ("adequate", "insufficient", "unknown"):
        counts = summary["confusion_matrix"][expected]
        lines.append(f"| {expected} | {counts['adequate']} | {counts['insufficient']} | {counts['unknown']} |")
    lines.extend([
        "",
        "| Case | Expected | Actual | Match | Candidates | Feasible | Infeasible | Projection |",
        "|---|---|---|---:|---:|---:|---:|---|",
    ])
    for row in result["cases"]:
        lines.append(
            f"| {row['case_id']} | {row['expected']} | {row['actual']} | "
            f"{'yes' if row['match'] else '**NO**'} | {row['candidate_state_count']} | "
            f"{row['feasible_state_count_recomputed']} | {row['infeasible_state_count_recomputed']} | "
            f"`{row['projection_id']}` |"
        )
    lines.extend(["", "## Independently revalidated counterexamples", ""])
    for row in result["cases"]:
        witness = row["result"].get("counterexample")
        if not witness:
            continue
        independent = row["counterexample_revalidation"]
        lines.extend([
            f"### {row['case_id']}", "",
            f"Separate reference-model validation: **{'valid' if independent['valid'] else 'INVALID'}** — {independent['reason']}.",
            f"State 1: `{_state_facts(witness['state_1'])}`; state 2: `{_state_facts(witness['state_2'])}`.",
            f"Recomputed authorization labels: `{row['counterexample_labels_recomputed']}`; retained observations equal: `true`.",
            f"Differing raw facts: `{', '.join(witness['differing_facts'])}`.",
            f"Projection route: `{row['projection_events']}`; InventoryItem report updates: `{row['inventory_item_report_updates']}`.",
            f"Identical retained observations: `{_format_observation(witness['observation_1'])}`.",
            "",
        ])
    lines.extend([
        "## Adequate coarse cases",
        "",
        "The following non-exact projections were expected adequate and were not flagged insufficient: "
        + ", ".join(row["case_id"] for row in result["cases"] if row["adequate_coarse_case"]) + ".",
        "",
        "## Scope",
        "",
        "These are transparent development and known regression fixtures. The findings establish behavior "
        "of the finite authorization model and retained-report projections only. App reachability is not "
        "asserted for these generated pairs, and the results do not establish incorrect decisions by the "
        "complete VSA pipeline. No M5 integration or Step 7 held-out evaluation was run.",
        "",
        "Exact machine-readable records: `development_fixture_results.json`.",
        "",
    ])
    return "\n".join(lines)


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    results = run_m4()
    results["manifest_sha256"] = _sha256(MANIFEST_PATH)
    results["source_sha256"] = {
        name: _sha256(HARNESS_DIR / name) for name in (
            "granularity_analysis.py", "granularity_model.py",
            "granularity_projection.py", "granularity_m4.py",
            "run_granularity_m4.py",
        )
    }
    JSON_PATH.write_text(json.dumps(results, indent=2, sort_keys=True, allow_nan=False) + "\n")
    REPORT_PATH.write_text(_render_report(results))
    summary = results["summary"]
    print(f"M4 fixtures: {summary['expected_matches']}/{summary['case_count']} expected labels matched")
    print(f"Counterexamples revalidated by separate reference-model validator: {summary['reference_model_revalidated_witness_count']}/{summary['insufficient_witness_count']}")
    print(f"Adequate coarse false alarms: {summary['adequate_coarse_false_alarm_count']}")
    print(f"Results: {JSON_PATH}")
    if not summary["all_expected_results_match"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()

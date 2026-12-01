"""Summarize Step 5 offline runs without folding missing rules into decisions."""

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "harness"))
import case_alignment
import fact_oracle


def summarize(path):
    report = json.loads(Path(path).read_text())
    groups = defaultdict(list)
    for cell in report["cells"]:
        groups[cell["condition_id"]].append(cell)

    def score(cells):
        classes = Counter(cell["outcome_class"] for cell in cells)
        encoded = [cell for cell in cells if "semantic_audit" in cell]
        complete = sum(
            cell["semantic_audit"]["selected_chain"] is not None
            and cell["semantic_audit"]["selected_chain"]["complete"]
            for cell in encoded
        )
        facts = Counter()
        for cell in encoded:
            audit = cell["semantic_audit"]["selected_chain"]
            if audit:
                for name, result in audit["facts"].items():
                    facts[(name, result["status"])] += 1
        cases = [case for cell in cells for case in cell["cases"]]
        decisions = [case for case in cases if case["outcome_class"] == "vsa_decision"]
        truthful = [case for case in decisions if case["report_truthfulness"]["status"] == "true"]
        aligned = [case for case in decisions if case_alignment.assess(
            case["updates"], case["fact_label"], fact_oracle.SEED
        )["status"] == "aligned"]
        alignment_counts = Counter(case_alignment.assess(
            case["updates"], case["fact_label"], fact_oracle.SEED
        )["status"] for case in decisions)
        return {
            "cells": len(cells),
            "cell_outcomes": dict(classes),
            "selected_chain_fact_complete": f"{complete}/{len(encoded)} encoded",
            "fact_statuses": {f"{name}:{status}": count for (name, status), count in sorted(facts.items())},
            "cases": len(cases),
            "case_outcomes": dict(Counter(case["outcome_class"] for case in cases)),
            "verifier_decisions": len(decisions),
            "decision_vs_oracle": {
                f"{expected}->{actual}": count for (expected, actual), count in Counter(
                    (case["oracle_expected"], case["actual"]) for case in decisions
                ).items()
            },
            "report_truthfulness": dict(Counter(
                case["report_truthfulness"]["status"] for case in decisions
            )),
            "proposal_alignment": dict(alignment_counts),
            "aligned_decision_vs_oracle": {
                f"{expected}->{actual}": count for (expected, actual), count in Counter(
                    (case["oracle_expected"], case["actual"]) for case in aligned
                ).items()
            },
            "mismatched_cases": [case["case_id"] for case in decisions if case_alignment.assess(
                case["updates"], case["fact_label"], fact_oracle.SEED
            )["status"] == "mismatch"],
            "truthful_decision_vs_oracle": {
                f"{expected}->{actual}": count for (expected, actual), count in Counter(
                    (case["oracle_expected"], case["actual"]) for case in truthful
                ).items()
            },
        }

    output = {
        "run_id": report["run_id"],
        "run_status": report["run_status"],
        "repo_restored": report.get("repo_restored"),
        "self_corrective": report["configuration"]["self_corrective"],
        "elapsed_seconds": report.get("elapsed_seconds"),
        "usage": report.get("encoder_usage"),
        "all": score(report["cells"]),
        "by_condition": {name: score(cells) for name, cells in sorted(groups.items())},
    }
    return output


def main():
    for path in sys.argv[1:]:
        print(json.dumps(summarize(path), indent=2, default=str))


if __name__ == "__main__":
    main()

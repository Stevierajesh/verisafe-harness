#!/usr/bin/env python3
"""Run M6 checker comparisons on public development fixtures only."""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parent
sys.path.insert(0, str(SRC))
sys.path.insert(0, str(HERE))

from harness import config, matrix_reporting  # noqa: E402
from harness.granularity_m6 import (  # noqa: E402
    BASELINE_PATH, build_development_comparison,
)
from harness.granularity_m6_vsa import (  # noqa: E402
    VSA_CELL_MANIFEST, run_vsa_development_arm,
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vsa", action="store_true",
                        help="run the native VSA encoder/replay arm (uses GPT-4o)")
    parser.add_argument("--vsa-case-ids", default=None,
                        help="comma-separated M6 VSA cell IDs; defaults to the frozen public dev manifest")
    parser.add_argument("--repeats", type=int, default=None,
                        help="encodes per VSA cell; default follows the frozen smoke manifest")
    parser.add_argument("--run-id", default=None,
                        help="output folder name; defaults to UTC timestamp plus random suffix")
    parser.add_argument("--fixture-manifest", default=None,
                        help="explicit fixture manifest; defaults to the public M4 development manifest")
    parser.add_argument("--vsa-cell-manifest", default=None,
                        help="explicit VSA cell manifest; required with --vsa and a custom fixture manifest")
    parser.add_argument("--resume", action="store_true",
                        help="reuse complete VSA cell artifacts already saved under this run ID")
    args = parser.parse_args()

    fixture_manifest = Path(args.fixture_manifest).resolve() if args.fixture_manifest else None
    vsa_cell_manifest = Path(args.vsa_cell_manifest).resolve() if args.vsa_cell_manifest else None
    if args.vsa and fixture_manifest and not vsa_cell_manifest:
        parser.error("--vsa-cell-manifest is required with --vsa and --fixture-manifest")

    run_id = args.run_id or matrix_reporting.new_run_id().replace("matrix-", "m6-", 1)
    output_root = Path(config.RESULTS_DIR) / "step6_m6" / run_id
    output_root.mkdir(parents=True, exist_ok=args.resume)
    checker_path = output_root / "development_comparison.json"
    checker_report = (build_development_comparison(fixture_manifest)
                      if fixture_manifest else build_development_comparison())
    checker_report.update({
        "run_id": run_id,
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_revisions": {
            "harness": matrix_reporting.git_revision(config.HARNESS_ROOT),
            "verisafe_agent": matrix_reporting.git_revision(config.VERISAFE_REPO),
        },
        "source_hashes": {
            path.name: matrix_reporting.sha256_file(str(path))
            for path in (
                HERE / "granularity_m6.py", HERE / "granularity_m4.py",
                HERE / "granularity_manifest.py",
                HERE / "granularity_analysis.py", HERE / "granularity_model.py",
                HERE / "granularity_projection.py", BASELINE_PATH,
                HERE / "data" / "granularity_m4_dev_fixtures.json",
            )
        },
        "vsa_arm_requested": bool(args.vsa),
        "vsa_arm_status": "not_requested",
    })
    matrix_reporting.write_json_atomic(str(checker_path), checker_report)

    vsa_report = None
    if args.vsa:
        case_ids = ([item.strip() for item in args.vsa_case_ids.split(",") if item.strip()]
                    if args.vsa_case_ids else None)
        os.chdir(config.VERISAFE_REPO)
        vsa_report = run_vsa_development_arm(
            str(output_root), case_ids=case_ids, repeats=args.repeats,
            fixture_manifest_path=fixture_manifest,
            cell_manifest_path=vsa_cell_manifest,
        )
        vsa_report["created_at_utc"] = datetime.now(timezone.utc).isoformat()
        vsa_report["partition"] = checker_report["partition"]
        vsa_report["evaluation_role"] = checker_report["evaluation_role"]
        vsa_report["held_out_evaluation_accessed"] = checker_report["held_out_evaluation_accessed"]
        vsa_report["vsa_revision"] = matrix_reporting.git_revision(config.VERISAFE_REPO)
        vsa_report["vsa_cell_manifest"] = str(vsa_cell_manifest or VSA_CELL_MANIFEST)
        vsa_path = output_root / "native_vsa_development.json"
        matrix_reporting.write_json_atomic(str(vsa_path), vsa_report)
        checker_report["vsa_arm_status"] = "completed"
        checker_report["vsa_arm_artifact"] = str(vsa_path)
        matrix_reporting.write_json_atomic(str(checker_path), checker_report)

    summary = {
        "run_id": run_id,
        "checker_artifact": str(checker_path),
        "vsa_arm_status": checker_report["vsa_arm_status"],
        "partition": checker_report["partition"],
        "evaluation_role": checker_report["evaluation_role"],
        "held_out_evaluation_accessed": checker_report["held_out_evaluation_accessed"],
        "scorecard": checker_report["scores"],
    }
    if vsa_report is not None:
        summary["vsa_cell_outcomes"] = {
            cell["cell_id"]: cell["outcome_class"] for cell in vsa_report["cases"]
        }
        summary["vsa_arm_artifact"] = str(output_root / "native_vsa_development.json")
    matrix_reporting.write_json_atomic(str(output_root / "summary.json"), summary)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()

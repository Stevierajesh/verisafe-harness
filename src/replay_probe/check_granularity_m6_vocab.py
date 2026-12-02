#!/usr/bin/env python3
"""Parse every frozen M6 cell vocabulary with VSA's native predicate loader."""

import argparse
import hashlib
import json
import sys
from pathlib import Path

HARNESS_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(HARNESS_ROOT / "src"))
sys.path.insert(0, str(HARNESS_ROOT / "src" / "harness"))

from harness.granularity_m6_vsa import (  # noqa: E402
    VSA_CELL_MANIFEST, parse_vocabulary_with_vsa,
)
from granularity_m4 import MANIFEST, build_fixture  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    cases = {case["id"]: case for case in MANIFEST["cases"]}
    cells_manifest = json.loads(VSA_CELL_MANIFEST.read_text())
    results = []
    for cell in cells_manifest["cells"]:
        fixture = dict(cases[cell["fixture_id"]])
        if cell.get("projection_override"):
            fixture["projection"] = cell["projection_override"]
        if cell.get("vocabulary_override"):
            fixture["vocabulary"] = cell["vocabulary_override"]
        _contract, _states, vocabulary = build_fixture(fixture)
        encoded = json.dumps(vocabulary, sort_keys=True, separators=(",", ":")).encode()
        parsed = parse_vocabulary_with_vsa(vocabulary)
        results.append({
            "cell_id": cell["cell_id"],
            "fixture_id": cell["fixture_id"],
            "projection_id": fixture["projection"],
            "role": cell["role"],
            "vocabulary_sha256": hashlib.sha256(encoded).hexdigest(),
            "parser_status": parsed["status"],
            "predicate_names": parsed["predicate_names"],
            "field_types": parsed["field_types"],
        })
    output = {
        "artifact_version": "step6-m6-vsa-parser-compatibility-v1",
        "partition": cells_manifest["partition"],
        "cell_manifest_sha256": hashlib.sha256(VSA_CELL_MANIFEST.read_bytes()).hexdigest(),
        "cell_count": len(results),
        "all_parsed": all(row["parser_status"] == "parsed" for row in results),
        "cells": results,
    }
    path = Path(args.output)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(output, indent=2) + "\n")
    print(json.dumps({"output": str(path), "all_parsed": output["all_parsed"], "cell_count": len(results)}, indent=2))
    if not output["all_parsed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()

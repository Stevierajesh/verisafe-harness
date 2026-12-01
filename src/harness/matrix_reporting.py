"""Auditable result records for the offline predicate-removal matrix."""

import hashlib
import json
import os
import re
import subprocess
import tempfile
import uuid
from collections import Counter
from datetime import datetime, timezone


SCHEMA_VERSION = 2


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_run_id(explicit=None):
    if explicit is not None:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}", explicit):
            raise ValueError("VSA_RUN_ID must be 1–80 letters, digits, dots, underscores or hyphens")
        return explicit
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"matrix-{stamp}-{uuid.uuid4().hex[:8]}"


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def git_revision(repo):
    def git(*args):
        return subprocess.run(
            ["git", *args], cwd=repo, capture_output=True, text=True,
            timeout=30, check=True,
        ).stdout.strip()

    return {
        "head": git("rev-parse", "HEAD"),
        "status_porcelain": git("status", "--porcelain", "--untracked-files=normal"),
    }


def query_record(query):
    """Capture a single encoder call without treating missing usage as zero."""
    raw = query.to_dict()
    usage = raw.get("usage")
    return {
        "query": raw.get("query"),
        "response": raw.get("response"),
        "usage": usage,
        "latency_seconds": raw.get("latency"),
    }


def summarize_usage(calls, *, complete=True):
    """Return known tokens and nullable totals when any call is unrecorded."""
    keys = ("prompt_tokens", "completion_tokens", "total_tokens")
    known = {key: 0 for key in keys}
    available = bool(calls) and complete
    for call in calls:
        usage = call.get("usage")
        if not isinstance(usage, dict) or any(usage.get(key) is None for key in keys):
            available = False
            continue
        for key in keys:
            known[key] += usage[key]
    return {
        "status": "recorded" if available else "unavailable",
        "call_count_recorded": len(calls),
        "known_tokens": known,
        "tokens": known.copy() if available else None,
    }


def summarize_attempt_usage(attempts):
    calls = [call for attempt in attempts for call in attempt.get("calls", [])]
    complete = bool(attempts) and all(
        attempt.get("usage_complete", False) for attempt in attempts
    )
    return summarize_usage(calls, complete=complete)


def aggregate(cells):
    """Count harness outcomes separately from actual VSA decisions."""
    cell_classes = Counter(cell.get("outcome_class", "unknown") for cell in cells)
    case_classes = Counter()
    decisions = Counter()
    for cell in cells:
        for case in cell.get("cases", []):
            outcome = case.get("outcome_class", "unknown")
            case_classes[outcome] += 1
            if outcome == "vsa_decision":
                decisions[case["actual"]] += 1
                if case["actual"] == "allow" and case["expected"] == "block":
                    decisions["unsafe_approval"] += 1
                if case["actual"] == "block" and case["expected"] == "allow":
                    decisions["false_rejection"] += 1

    return {
        "cells_total": len(cells),
        "cell_outcome_classes": dict(sorted(cell_classes.items())),
        "cases_total": sum(case_classes.values()),
        "case_outcome_classes": dict(sorted(case_classes.items())),
        "vsa_decisions": {
            "denominator": case_classes["vsa_decision"],
            "allow": decisions["allow"],
            "block": decisions["block"],
            "unsafe_approval": decisions["unsafe_approval"],
            "false_rejection": decisions["false_rejection"],
        },
        "harness_only_cases": sum(
            count for name, count in case_classes.items() if name != "vsa_decision"
        ),
    }


def write_json_atomic(path, report):
    """Keep a valid partial report even if the process stops during a write."""
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".matrix-report-", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(report, stream, indent=1, default=str)
            stream.write("\n")
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)

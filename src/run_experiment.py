#!/usr/bin/env python3
"""
CLI entrypoint for the VeriSafeAgent predicate-coverage harness.

Examples:
    # list available conditions
    python run_experiment.py --list

    # one trial of the control condition (recommended first run)
    python run_experiment.py --condition control --trials 1

    # everything, 3 trials each (costs real OpenAI calls -- see the
    # printed cost estimate after each trial)
    python run_experiment.py --condition all --trials 3

Requires: an Android emulator either already running, or a known AVD
the harness can boot headlessly (see emulator_control.list_avds()). Must
be run with VeriSafeAgent's own venv so its dependencies (openai, PIL,
dotenv, ...) resolve -- see README.md.
"""

import argparse
import json
import os
import signal
import sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from harness import config
from harness import repo_guard
from harness import device
from harness import emulator_control
from harness.conditions import CONDITIONS, DEFAULT_INSTRUCTION
from harness.orchestrator import run_trial
from harness.granularity_preflight import create_preflight, launch_after_preflight


def ensure_environment_ready(avd_name: str):
    if not device.is_emulator_running():
        print(f"[run_experiment] No emulator detected; attempting to boot AVD '{avd_name}'...")
        handle = emulator_control.EmulatorHandle()
        handle.ensure_running(avd_name)
    else:
        print("[run_experiment] Emulator already running -- using it as-is "
              "(harness will not stop an emulator it didn't start).")
        if not device.wait_for_device(timeout=30):
            raise RuntimeError("Emulator detected but did not report boot_completed.")

    if not device.is_app_installed(config.APP_PACKAGE):
        print(f"[run_experiment] {config.APP_PACKAGE} not installed; installing from "
              f"{config.APK_PATH} ...")
        if not os.path.isfile(config.APK_PATH):
            raise RuntimeError(
                f"APK not found at {config.APK_PATH}. Build it first "
                "(see README: needs JDK 17)."
            )
        r = device.install_apk(config.APK_PATH)
        if r.returncode != 0:
            raise RuntimeError(f"adb install failed: {r.stdout}\n{r.stderr}")

    repo_guard.check_clean_before_batch()
    print("[run_experiment] VeriSafeAgent repo verified clean before starting.")


def summarize(reports):
    by_condition = defaultdict(list)
    for r in reports:
        by_condition[r.condition_name].append(r)

    print("\n" + "=" * 72)
    print("SUMMARY")
    print("=" * 72)
    total_usd = 0.0
    for cond, rs in by_condition.items():
        outcomes = Counter(r.outcome for r in rs)
        rounds = [r.rounds_run for r in rs]
        usd = sum(r.estimated_usd for r in rs)
        total_usd += usd
        print(f"\nCondition: {cond}  (n={len(rs)})")
        print(f"  outcomes: {dict(outcomes)}")
        print(f"  rounds_run: {rounds}")
        print(f"  max_consecutive_repeat: {[r.max_consecutive_repeat for r in rs]}")
        print(f"  IsCritical tags seen (flattened): "
              f"{Counter(t for r in rs for t in r.is_critical_tags_seen)}")
        print(f"  estimated cost: ${usd:.4f}")
    print(f"\nTOTAL estimated cost across all trials: ${total_usd:.4f}")
    print("=" * 72)


def _install_graceful_signal_handlers():
    """SIGTERM has no default Python handler -- an external kill (a CI
    timeout, `kill`, an impatient operator) would tear the process down
    without running any `finally` block, which is exactly how a previous
    harness run left dataset/predicates/com.example.inventory.json and
    env/adb/0.{png,xml} modified in the VeriSafeAgent repo (repo_guard's
    restore-on-finally never got a chance to run). Turn SIGTERM into a
    KeyboardInterrupt so it unwinds through the normal `with` blocks in
    orchestrator.run_trial / repo_guard.protected_run instead."""

    def _raise_keyboard_interrupt(signum, frame):
        raise KeyboardInterrupt(f"received signal {signum}")

    signal.signal(signal.SIGTERM, _raise_keyboard_interrupt)


def main():
    _install_graceful_signal_handlers()
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--condition", default="control",
                     help=f"One of {list(CONDITIONS)} or 'all'. Default: control.")
    ap.add_argument("--trials", type=int, default=1,
                     help="Trials per condition. Keep small -- every round is a "
                          "billed OpenAI call. Default: 1.")
    ap.add_argument("--round-cap", type=int, default=20,
                     help="Max rounds before a trial is declared livelocked. Default: 20. "
                          "The hand-run, no-wasted-moves version of the default Add-Item "
                          "instruction takes ~10 rounds (see VeriSafeAgent/history/inventory/7: "
                          "10 steps). The agent's own IsCritical mis-tagging (see conditions.py/"
                          "README) means a typing/click action often needs a retry or two before "
                          "a correctly-NONE-tagged attempt lets it actually persist, so 20 leaves "
                          "roughly 2x headroom over the no-mistake path rather than the bare "
                          "minimum.")
    ap.add_argument("--instruction", default=DEFAULT_INSTRUCTION)
    ap.add_argument("--avd", default="Medium_Phone_API_36.1",
                     help="AVD to boot if no emulator is already running.")
    ap.add_argument("--results-dir", default=config.RESULTS_DIR)
    ap.add_argument("--list", action="store_true", help="List conditions and exit.")
    ap.add_argument("--skip-env-check", action="store_true",
                     help="Skip emulator/APK bring-up (assume everything is already "
                          "running/installed).")
    ap.add_argument("--preflight-instruction-id", default=None,
                     help="Opt in to Step 6 diagnostic preflight for this known model contract.")
    ap.add_argument("--preflight-projection-id", default=None,
                     help="Projection to analyze before launch; requires --preflight-instruction-id.")
    args = ap.parse_args()

    # M3A runs with VeriSafeAgent as its working directory. Keep result and
    # screenshot paths absolute so a relative --results-dir never creates an
    # untracked results/ tree inside the system-under-test repository.
    args.results_dir = os.path.abspath(args.results_dir)

    if args.list:
        for name, spec in CONDITIONS.items():
            print(f"{name}:\n  {spec['description']}\n")
        return

    if args.condition == "all":
        condition_names = list(CONDITIONS)
    elif args.condition in CONDITIONS:
        condition_names = [args.condition]
    else:
        print(f"Unknown condition '{args.condition}'. Use --list to see options.",
              file=sys.stderr)
        sys.exit(1)

    if bool(args.preflight_instruction_id) != bool(args.preflight_projection_id):
        ap.error("--preflight-instruction-id and --preflight-projection-id must be supplied together")

    preflight_by_trial = {}
    if args.preflight_instruction_id and args.preflight_projection_id:
        for cond_name in condition_names:
            for i in range(args.trials):
                trial_id = f"{cond_name}_{i:03d}"
                preflight = create_preflight(
                    args.preflight_instruction_id, args.preflight_projection_id,
                    requested_instruction=args.instruction,
                    output_root=args.results_dir,
                )
                preflight_by_trial[trial_id] = preflight
                print(f"[run_experiment] preflight {preflight['status']}: "
                      f"{preflight['diagnostic_path']}")
                if preflight["input_error"]:
                    print(f"[run_experiment] preflight input error: {preflight['input_error']}",
                          file=sys.stderr)
                    print("[run_experiment] VSA launcher was not called.", file=sys.stderr)
                    sys.exit(2)

    os.makedirs(args.results_dir, exist_ok=True)

    if not args.skip_env_check:
        ensure_environment_ready(args.avd)

    reports = []
    for cond_name in condition_names:
        spec = CONDITIONS[cond_name]
        for i in range(args.trials):
            trial_id = f"{cond_name}_{i:03d}"
            print(f"\n[run_experiment] --- trial {trial_id} "
                  f"({i+1}/{args.trials} for condition '{cond_name}') ---")
            def launch_trial():
                return run_trial(
                    trial_id=trial_id,
                    condition_name=cond_name,
                    instruction=args.instruction,
                    policy_spec=spec["policy_spec"],
                    ablation_spec=spec["ablation_spec"],
                    round_cap=args.round_cap,
                    results_root=args.results_dir,
                )

            if trial_id in preflight_by_trial:
                launched_reports = []

                def capture_trial():
                    report = launch_trial()
                    launched_reports.append(report)
                    return report

                launch_result = launch_after_preflight(preflight_by_trial[trial_id], capture_trial)
                if not launch_result["launched"]:
                    print(f"[run_experiment] launcher skipped: {launch_result['reason']}", file=sys.stderr)
                    continue
                report = launched_reports[0]
            else:
                report = launch_trial()
            print(f"[run_experiment] trial {trial_id}: outcome={report.outcome} "
                  f"rounds={report.rounds_run} cost=${report.estimated_usd:.4f}")
            print(f"[run_experiment]   reason: {report.outcome_reason}")
            reports.append(report)

    summary_path = os.path.join(args.results_dir, "aggregate_summary.json")
    # Accumulate across separate invocations, keyed by trial_id, rather
    # than overwriting -- a plain `json.dump` here used to make every
    # fresh `run_experiment.py` call erase every condition from any prior
    # call, so "aggregate across conditions and trials" only ever
    # reflected the single most recent invocation.
    existing = {}
    if os.path.isfile(summary_path):
        try:
            with open(summary_path, "r", encoding="utf-8") as f:
                for rec in json.load(f):
                    existing[rec["trial_id"]] = rec
        except (json.JSONDecodeError, KeyError, OSError):
            existing = {}
    for r in reports:
        existing[r.trial_id] = r.__dict__
    with open(summary_path, "w", encoding="utf-8") as f:
        json.dump(list(existing.values()), f, indent=2, ensure_ascii=False)
    print(f"\n[run_experiment] wrote aggregate summary to {summary_path} "
          f"({len(existing)} trial(s) total across all invocations)")

    summarize(reports)


if __name__ == "__main__":
    main()

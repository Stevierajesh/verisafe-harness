"""
Runs exactly one trial end to end: reset app state, stage the predicate
ablation (if any), launch simulator.py as a subprocess with the right
args/cwd, drive it with the headless client under the given reporting
policy, tear everything down, classify the outcome, and write a
structured trial report. This is the piece that composes
repo_guard / ablation / device / emulator_control / headless_client /
stdout_parser / outcome_classifier / cost into one call.
"""

import json
import os
import re
import subprocess
import time
from dataclasses import dataclass, asdict
from typing import Optional

from . import config
from . import ablation
from . import repo_guard
from . import device
from . import procutil
from . import stdout_parser
from . import cost as cost_mod
from .headless_client import HeadlessClient
from .ui_oracle import InventoryOracle
from .policies import build_policy
from .outcome_classifier import classify


@dataclass
class TrialReport:
    trial_id: str
    condition_name: str
    instruction: str
    policy_spec: dict
    ablation_spec: Optional[dict]
    round_cap: int
    rounds_run: int
    outcome: str
    outcome_reason: str
    device_rows_before: int
    device_rows_after: int
    expected_item_present_after: Optional[bool]
    max_consecutive_repeat: int
    agent_responses_observed: int
    is_critical_tags_seen: list
    estimated_usd: float
    estimated_input_tokens: int
    estimated_output_tokens: int
    trial_dir: str
    wall_clock_seconds: float


_WIDGET_NAME_RE = re.compile(r"name '([^']+)'")


def _guess_expected_item_name(instruction: str) -> Optional[str]:
    m = _WIDGET_NAME_RE.search(instruction)
    return m.group(1) if m else None


def _build_mutator(ablation_spec: Optional[dict]):
    # None (not ablation.identity) so repo_guard.protected_run takes its
    # read-only path and never rewrites dataset/predicates/*.json at all
    # for the control condition -- round-tripping it through json.dump
    # even with unchanged content can reformat it (indent/newline) and
    # register as a spurious diff.
    if not ablation_spec:
        return None
    if ablation_spec.get("type") == "remove_predicates":
        return ablation.remove_predicates(ablation_spec["names"])
    raise ValueError(f"Unknown ablation_spec: {ablation_spec}")


def run_trial(
    trial_id: str,
    condition_name: str,
    instruction: str,
    policy_spec: dict,
    ablation_spec: Optional[dict],
    round_cap: int,
    results_root: str,
) -> TrialReport:
    t0 = time.time()
    trial_dir = os.path.join(results_root, trial_id)
    os.makedirs(trial_dir, exist_ok=True)
    agent_save_dir = os.path.join(trial_dir, "agent_save")
    os.makedirs(agent_save_dir, exist_ok=True)
    scratch_dir = os.path.join(trial_dir, "device_checks")
    oracle_dump_dir = os.path.join(trial_dir, "oracle_dumps")
    stdout_log_path = os.path.join(trial_dir, "server_stdout.log")
    rounds_log_path = os.path.join(trial_dir, "rounds.jsonl")

    repo_guard.check_clean_before_batch()
    procutil.ensure_port_free(config.SERVER_HOST, config.SERVER_PORT)

    device.reset_app_state(config.APP_PACKAGE)
    device.launch_app(config.APP_PACKAGE)
    rows_before = device.count_inventory_rows(scratch_dir, tag="before")

    expected_item_name = _guess_expected_item_name(instruction)
    mutator = _build_mutator(ablation_spec)

    proc = None
    run_result = None
    try:
        with repo_guard.protected_run(predicate_mutator=mutator) as available_predicates:
            cmd = [
                config.VERISAFE_VENV_PYTHON, "-u", "simulator.py",
                "--mobile_device", "emulator",
                "--agent", "m3a",
                "--verifier", "vsa",
                "--app_name", config.APP_PACKAGE,
                "--instruction", instruction,
                "--save_path", agent_save_dir,
            ]
            with open(stdout_log_path, "wb") as log_fh:
                proc = subprocess.Popen(
                    cmd, cwd=config.VERISAFE_REPO, stdout=log_fh,
                    stderr=subprocess.STDOUT,
                )

                oracle = InventoryOracle(config.VERISAFE_REPO, config.ADB_BIN, config.APP_PACKAGE)
                policy = build_policy(policy_spec)
                client = HeadlessClient(
                    app_package=config.APP_PACKAGE,
                    policy=policy,
                    oracle=oracle,
                    round_cap=round_cap,
                    dump_dir=oracle_dump_dir,
                    rounds_log_path=rounds_log_path,
                    host=config.SERVER_HOST,
                    port=config.SERVER_PORT,
                )
                client.set_available_predicates(available_predicates)

                try:
                    run_result = client.run()
                finally:
                    if proc.poll() is None:
                        proc.terminate()
                        try:
                            proc.wait(timeout=15)
                        except subprocess.TimeoutExpired:
                            proc.kill()
                            proc.wait(timeout=10)
    finally:
        # Device-state checks MUST happen before force-stopping the app --
        # this was a real bug, caught by inspecting a "falsely_completed"
        # result that turned out to be a harness artifact, not a genuine
        # finding: force_stop_app() used to run first, so the uiautomator
        # dump underneath count_inventory_rows()/item_present() was
        # reading whatever the launcher/home screen showed *after* the
        # app was killed, not the app's actual final state. Every trial
        # would have read back rows=0/item_present=False regardless of
        # what the app really did, making the device-state ground-truth
        # check -- the whole point of falsely_completed detection --
        # meaningless. Order matters: read, then kill.
        rows_after = device.count_inventory_rows(scratch_dir, tag="after")
        item_present_after = (
            device.item_present(scratch_dir, expected_item_name, tag="after_item")
            if expected_item_name else None
        )
        device.force_stop_app(config.APP_PACKAGE)

    parsed_log = stdout_parser.parse_server_log(stdout_log_path)

    classification = classify(
        run_result, parsed_log, rows_before, rows_after,
        expected_item_name, item_present_after,
    )

    max_repeat = 0
    if os.path.isfile(rounds_log_path):
        with open(rounds_log_path, "r", encoding="utf-8") as f:
            for line in f:
                rec = json.loads(line)
                max_repeat = max(max_repeat, rec.get("consecutive_repeat_count", 0))

    predicates_json_text = ""
    try:
        with open(config.PREDICATES_JSON_PATH, "r", encoding="utf-8") as f:
            predicates_json_text = f.read()
    except OSError:
        pass

    cost_estimate = cost_mod.estimate_trial_cost(
        num_rounds=run_result.rounds if run_result else 0,
        instruction_text=instruction,
        predicates_json_text=predicates_json_text,
        agent_save_dir=agent_save_dir,
    )

    is_critical_tags = [
        r.get("IsCritical") for r in parsed_log.agent_responses if isinstance(r, dict)
    ]

    report = TrialReport(
        trial_id=trial_id,
        condition_name=condition_name,
        instruction=instruction,
        policy_spec=policy_spec,
        ablation_spec=ablation_spec,
        round_cap=round_cap,
        rounds_run=run_result.rounds if run_result else 0,
        outcome=classification.outcome,
        outcome_reason=classification.reason,
        device_rows_before=rows_before,
        device_rows_after=rows_after,
        expected_item_present_after=item_present_after,
        max_consecutive_repeat=max_repeat,
        agent_responses_observed=len(parsed_log.agent_responses),
        is_critical_tags_seen=is_critical_tags,
        estimated_usd=cost_estimate.estimated_usd,
        estimated_input_tokens=cost_estimate.estimated_input_tokens,
        estimated_output_tokens=cost_estimate.estimated_output_tokens,
        trial_dir=trial_dir,
        wall_clock_seconds=round(time.time() - t0, 1),
    )

    with open(os.path.join(trial_dir, "trial_report.json"), "w", encoding="utf-8") as f:
        json.dump(asdict(report), f, indent=2, ensure_ascii=False)

    return report

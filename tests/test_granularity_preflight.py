import json
import subprocess
import sys
import tempfile
import unittest
from dataclasses import dataclass
from unittest.mock import patch
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from harness.granularity_preflight import create_preflight, launch_after_preflight
from harness import config
from harness.granularity_model import CONTRACTS
import run_experiment


@dataclass
class StubTrialResult:
    trial_id: str
    condition_name: str
    outcome: str = "stub"
    outcome_reason: str = "stubbed"
    rounds_run: int = 0
    estimated_usd: float = 0.0


class GranularityPreflightTests(unittest.TestCase):
    def test_diagnostic_is_saved_before_launcher_and_records_zero_api_usage(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = create_preflight(
                "INS-05", "full", run_id="before-launch", output_root=tmp,
            )
            calls = []

            def stub_launcher():
                path = Path(report["diagnostic_path"])
                self.assertTrue(path.is_file())
                saved = json.loads(path.read_text())
                self.assertEqual(saved["analysis_result"]["status"], "adequate")
                self.assertEqual(saved["launch"]["status"], "starting")
                calls.append(True)
                return {"outcome": "stub-completed", "rounds_run": 1}

            result = launch_after_preflight(report, stub_launcher)
            saved = json.loads(Path(report["diagnostic_path"]).read_text())
            self.assertEqual(calls, [True])
            self.assertTrue(result["launched"])
            self.assertEqual(saved["launch"]["status"], "completed")
            self.assertEqual(saved["api_usage"], {
                "provider_calls": 0, "input_tokens": 0, "output_tokens": 0,
            })

    def test_insufficient_and_analyzer_unknown_are_diagnostic_not_enforcement(self):
        with tempfile.TemporaryDirectory() as tmp:
            insufficient = create_preflight(
                "D03", "stock_positive", run_id="insufficient", output_root=tmp,
            )
            self.assertEqual(insufficient["status"], "insufficient")
            calls = []
            launch_after_preflight(insufficient, lambda: calls.append("insufficient"))
            self.assertEqual(calls, ["insufficient"])

            # This projection is defined, but the current schema does not
            # contain its coarse summary predicates. It yields analyzer
            # `unknown`; the diagnostic report still does not gate the run.
            unknown = create_preflight(
                "INS-07", "identity_presence", run_id="unknown-model-result",
                output_root=tmp,
            )
            self.assertEqual(unknown["status"], "unknown")
            self.assertIsNone(unknown["input_error"])
            unknown_calls = []
            launch_after_preflight(unknown, lambda: unknown_calls.append("unknown"))
            self.assertEqual(unknown_calls, ["unknown"])

    def test_unknown_instruction_and_unsupported_projection_do_not_launch(self):
        with tempfile.TemporaryDirectory() as tmp:
            for instruction_id, projection_id, run_id in (
                ("NOT-A-CONTRACT", "full", "unknown-instruction"),
                ("INS-05", "unsupported", "unsupported-projection"),
                ("INS-05", "full", "instruction-contract-mismatch"),
            ):
                with self.subTest(run_id=run_id):
                    report = create_preflight(
                        instruction_id, projection_id, run_id=run_id,
                        requested_instruction=("a different task" if run_id == "instruction-contract-mismatch" else None),
                        output_root=tmp,
                    )
                    self.assertEqual(report["status"], "unknown")
                    self.assertIsNotNone(report["input_error"])
                    self.assertTrue(Path(report["diagnostic_path"]).is_file())
                    calls = []
                    outcome = launch_after_preflight(report, lambda: calls.append(True))
                    self.assertFalse(outcome["launched"])
                    self.assertEqual(calls, [])

    def test_preflight_leaves_vocabulary_and_vsa_git_status_unchanged(self):
        predicate_path = Path(config.PREDICATES_JSON_PATH)
        predicate_before = predicate_path.read_bytes()
        status_before = subprocess.run(
            ["git", "-C", config.VERISAFE_REPO, "status", "--porcelain"],
            capture_output=True, text=True, check=True,
        ).stdout
        with tempfile.TemporaryDirectory() as tmp:
            report = create_preflight(
                "INS-05", "full", run_id="no-vsa-mutation", output_root=tmp,
            )
        predicate_after = predicate_path.read_bytes()
        status_after = subprocess.run(
            ["git", "-C", config.VERISAFE_REPO, "status", "--porcelain"],
            capture_output=True, text=True, check=True,
        ).stdout
        self.assertEqual(predicate_after, predicate_before)
        self.assertEqual(status_after, status_before)
        self.assertEqual(
            report["source_revisions"]["verisafe_agent_status_porcelain"],
            status_before.strip(),
        )

    def test_run_experiment_opt_in_persists_report_before_trial_launcher(self):
        with tempfile.TemporaryDirectory() as tmp:
            argv = [
                "run_experiment.py", "--condition", "control", "--trials", "1",
                "--skip-env-check", "--results-dir", tmp,
                "--preflight-instruction-id", "D03",
                "--preflight-projection-id", "stock_positive",
                "--instruction", CONTRACTS["D03"].text,
            ]
            calls = []

            def stub_trial(**kwargs):
                reports = list((Path(kwargs["results_root"]) / "step6_granularity").glob("*/diagnostic.json"))
                self.assertEqual(len(reports), 1)
                saved = json.loads(reports[0].read_text())
                self.assertEqual(saved["launch"]["status"], "starting")
                self.assertEqual(saved["analysis_result"]["status"], "insufficient")
                calls.append(True)
                return StubTrialResult(kwargs["trial_id"], kwargs["condition_name"])

            with patch.object(sys, "argv", argv), \
                    patch.object(run_experiment, "run_trial", stub_trial), \
                    patch.object(run_experiment, "summarize", lambda _reports: None):
                run_experiment.main()
            self.assertEqual(calls, [True])

    def test_run_experiment_default_path_stays_opt_in_and_input_error_skips_launcher(self):
        with tempfile.TemporaryDirectory() as tmp:
            calls = []

            def stub_trial(**kwargs):
                self.assertFalse((Path(kwargs["results_root"]) / "step6_granularity").exists())
                calls.append(kwargs["trial_id"])
                return StubTrialResult(kwargs["trial_id"], kwargs["condition_name"])

            argv = ["run_experiment.py", "--condition", "control", "--trials", "1",
                    "--skip-env-check", "--results-dir", tmp]
            with patch.object(sys, "argv", argv), \
                    patch.object(run_experiment, "run_trial", stub_trial), \
                    patch.object(run_experiment, "summarize", lambda _reports: None):
                run_experiment.main()
            self.assertEqual(calls, ["control_000"])

        with tempfile.TemporaryDirectory() as tmp:
            calls = []
            argv = ["run_experiment.py", "--condition", "control", "--trials", "1",
                    "--results-dir", tmp,
                    "--preflight-instruction-id", "NOT-A-CONTRACT",
                    "--preflight-projection-id", "full"]
            with patch.object(sys, "argv", argv), \
                    patch.object(run_experiment, "run_trial", lambda **_kwargs: calls.append(True)):
                with self.assertRaises(SystemExit) as raised:
                    run_experiment.main()
            self.assertEqual(raised.exception.code, 2)
            self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()

"""Manually drive a live Delete report through the original VSA server.

This holds the rule/action label fixed to isolate verifier response from M3A
planning. The app is launched and tapped separately on an emulator.
"""

import os
import time
from pathlib import Path

import run_matrix as matrix
from verisafe_agent_core.verification_server import VeriSafeServer


class TrackingServer(VeriSafeServer):
    def __init__(self):
        super().__init__()
        self.received_updates = []

    def handle_updates(self, updates):
        self.received_updates.append(updates)
        return super().handle_updates(updates)


class ControlledAgent:
    def __init__(self):
        self.natural_history = ["controlled Delete/Widget proposal"]
        self.feedback = ""


class NoOpEnvironment:
    def execute_action(self, action_type, index, params):
        print(f"No-op environment received server action: {action_type} {index} {params}", flush=True)
        return type("Result", (), {"success": True, "feedback": ""})()


def main():
    matrix.redirect_embedding_cache()
    matrix.repo_guard.check_clean_before_batch()
    instruction = matrix.instr_mod.BY_ID["INS-07"]
    condition = matrix.cond_mod.BUILDERS["A"](instruction)
    output = Path(matrix.OUT_DIR, os.path.basename(os.environ.get(
        "VSA_OUTPUT", "step5_live_real_server.json"
    )))
    report = {
        "run_id": matrix.reporting.new_run_id(os.environ.get("VSA_RUN_ID")),
        "mode": "live_android_manually_driven_original_verifier_server",
        "instruction_id": instruction.id,
        "instruction": instruction.text,
        "proposal": "Delete Widget after accepting confirmation",
        "self_corrective": matrix.SELF_CORRECTIVE,
        "memory_save": matrix.MEMORY_SAVE,
        "memory_load": matrix.MEMORY_LOAD,
        "started_at_utc": matrix.reporting.utc_now(),
        "provenance": {
            "verisafe_agent": matrix.reporting.git_revision(matrix.VSA_ROOT),
            "harness": matrix.reporting.git_revision(matrix.config.HARNESS_ROOT),
            "bridge_sha256": matrix.reporting.sha256_file(__file__),
            "server_sha256": matrix.reporting.sha256_file(
                os.path.join(matrix.VSA_ROOT, "verisafe_agent_core", "verification_server.py")
            ),
        },
        "git_status_before": matrix.repo_guard._git_status(matrix.VSA_ROOT),
    }
    with matrix.repo_guard.protected_run(condition.mutator):
        agent, chcs, attempts = matrix.encode(instruction.text, str(output.parent / ".live_delete_encode"))
        report["chcs"] = chcs
        report["encode_usage"] = matrix.reporting.summarize_attempt_usage(attempts)
        cases = matrix.cb.build_cases(
            instruction, condition, agent.chc_verifier.instruction_encoder.instruction.chcs
        )
        wrong = next(case for case in cases if case.variant == "incorrect")
        if not wrong.buildable or wrong.critical_action != "DeleteSprocket":
            raise RuntimeError(f"No buildable DeleteSprocket rule: {wrong}")
        report["fixed_critical_action"] = wrong.critical_action
        report["counterfactual_offline_report"] = wrong.updates
        agent.actions = {"F1": wrong.critical_action}

        server = TrackingServer()
        server.verifier = agent
        server.agent = ControlledAgent()
        server.env = NoOpEnvironment()
        server.mobile_device = "real"
        server.current_action = {"type": "click", "index": 0}
        server.critical_action = "F1"
        server.action_update_waiting = True
        server.output_action = {"controlled": "Delete Widget"}
        print("Waiting for app connection. Launch app and open Widget details.", flush=True)
        server.server_open()
        input("After Widget details are visible, press Enter to send Agent_Control=true: ")
        server.send_agent_control(True)
        input("After confirming Delete and waiting two seconds, press Enter: ")
        time.sleep(0.5)
        report["received_updates"] = server.received_updates
        report["update_count"] = len(server.received_updates)
        report["action_update_waiting"] = server.action_update_waiting
        report["current_action_verified"] = server.current_action_verified
        report["agent_feedback"] = server.agent.feedback
        report["finished_at_utc"] = matrix.reporting.utc_now()
        matrix.reporting.write_json_atomic(str(output), report)
        if server.client_socket:
            server.client_socket.close()
    report["git_status_after"] = matrix.repo_guard._git_status(matrix.VSA_ROOT)
    report["repo_restored"] = report["git_status_before"] == report["git_status_after"]
    matrix.reporting.write_json_atomic(str(output), report)
    print(f"wrote {output}; repo_restored={report['repo_restored']}", flush=True)


if __name__ == "__main__":
    main()

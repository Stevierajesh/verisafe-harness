"""
The headless replacement for mobile_app/emulator.py.

Drives one trial: connects to the verification server, and for every
Action it receives, asks the InventoryOracle what actually happened (or
would happen) and the active ReportingPolicy what to tell the server
about it, then sends that back. Imposes its own round cap and per-message
timeout, since VeriSafeServer.wait_for_client_update(timeout=None) is an
unconditional spin with nothing on the server side to stop it.

Writes one JSON object per line to `rounds_log_path` -- the per-round
structured log called for in the task. Agent-side detail (IsCritical,
Reason, Description, temp_formula) isn't visible on the socket at all; it
only exists in the simulator.py subprocess's stdout, so it's captured
separately (see orchestrator.py's raw stdout capture + stdout_parser.py)
and merged into these records as a post-processing step, matched
positionally round-by-round (the protocol is strictly request/response,
one round at a time, so position is a safe join key).
"""

import json
import time
from dataclasses import dataclass, asdict, field
from typing import Optional

from .protocol_client import ProtocolClient, _TIMEOUT
from .ui_oracle import InventoryOracle
from .policies import ReportingPolicy, PolicyContext


@dataclass
class RoundRecord:
    round_index: int
    t_action_received: float
    action: dict
    screen_before: str
    oracle_recognized: bool
    oracle_note: str
    ground_truth_updates: list
    reported_updates: list
    is_repeat_of_previous: bool
    consecutive_repeat_count: int


@dataclass
class TrialRunResult:
    outcome_hint: str  # "server_closed_connection" | "round_cap_hit" | "stalled" | "error"
    rounds: int
    detail: str = ""


class HeadlessClient:
    def __init__(
        self,
        app_package: str,
        policy: ReportingPolicy,
        oracle: InventoryOracle,
        round_cap: int,
        dump_dir: str,
        rounds_log_path: str,
        host: str = "127.0.0.1",
        port: int = 12345,
        per_message_timeout: float = 180.0,
        repeat_action_livelock_threshold: int = 9,
    ):
        self.app_package = app_package
        self.policy = policy
        self.oracle = oracle
        self.round_cap = round_cap
        self.dump_dir = dump_dir
        self.rounds_log_path = rounds_log_path
        self.host = host
        self.port = port
        self.per_message_timeout = per_message_timeout
        self.repeat_action_livelock_threshold = repeat_action_livelock_threshold

        self.client = ProtocolClient(host, port)
        self._log_fh = open(rounds_log_path, "w", encoding="utf-8")

        self._last_action = None
        self._consecutive_repeats = 0
        self._available_predicates = set()

    def _log(self, record: RoundRecord):
        self._log_fh.write(json.dumps(asdict(record), ensure_ascii=False) + "\n")
        self._log_fh.flush()

    def _actions_equal(self, a, b) -> bool:
        return a == b

    def run(self) -> TrialRunResult:
        self.client.connect()

        # Expect Agent_Control then appName (see VeriSafeServer.operate()).
        msg = self.client.next_message(timeout=self.per_message_timeout)
        if msg is _TIMEOUT or msg is None or msg.kind != "Agent_Control":
            return TrialRunResult("error", 0, f"expected Agent_Control, got {msg}")

        msg = self.client.next_message(timeout=self.per_message_timeout)
        if msg is _TIMEOUT or msg is None or msg.kind != "appName":
            return TrialRunResult("error", 0, f"expected appName, got {msg}")
        server_app_name = msg.raw["appName"]

        round_index = 0
        try:
            while round_index < self.round_cap:
                # Action_Verified(False) always precedes Action in the
                # emulator-mode branch of VeriSafeServer.operate().
                msg = self.client.next_message(timeout=self.per_message_timeout)
                if msg is _TIMEOUT:
                    return TrialRunResult("stalled", round_index,
                                           "no message within per_message_timeout "
                                           "waiting for Action_Verified")
                if msg is None:
                    return TrialRunResult("server_closed_connection", round_index)
                if msg.kind != "Action_Verified":
                    # Be lenient -- if ordering ever differs, just keep
                    # draining until we see an Action.
                    pass

                action_msg = msg
                if action_msg.kind != "Action":
                    action_msg = self.client.next_message(timeout=self.per_message_timeout)
                    if action_msg is _TIMEOUT:
                        return TrialRunResult("stalled", round_index,
                                               "no Action within per_message_timeout")
                    if action_msg is None:
                        return TrialRunResult("server_closed_connection", round_index)
                    if action_msg.kind != "Action":
                        continue  # ignore unrelated messages, keep waiting

                action = action_msg.raw["Action"]

                elements = self.oracle.fetch_elements(self.dump_dir, round_index)
                oracle_result = self.oracle.ground_truth_updates(action, elements)

                ctx = PolicyContext(
                    round_index=round_index,
                    action=action,
                    available_predicate_names=self._available_predicates,
                )
                reported = self.policy.apply(oracle_result.updates, ctx)

                is_repeat = self._actions_equal(action, self._last_action)
                self._consecutive_repeats = self._consecutive_repeats + 1 if is_repeat else 1
                self._last_action = action

                self._log(RoundRecord(
                    round_index=round_index,
                    t_action_received=time.time(),
                    action=action,
                    screen_before=oracle_result.screen_before,
                    oracle_recognized=oracle_result.recognized,
                    oracle_note=oracle_result.note,
                    ground_truth_updates=oracle_result.updates,
                    reported_updates=reported,
                    is_repeat_of_previous=is_repeat,
                    consecutive_repeat_count=self._consecutive_repeats,
                ))

                self.client.send_update(server_app_name, reported)
                round_index += 1

                if self._consecutive_repeats >= self.repeat_action_livelock_threshold:
                    return TrialRunResult(
                        "round_cap_hit", round_index,
                        f"same action repeated {self._consecutive_repeats}x consecutively "
                        "-- treating as livelock without waiting out the full round cap",
                    )

            return TrialRunResult("round_cap_hit", round_index, "round cap reached")
        finally:
            self._log_fh.close()
            self.client.close()

    def set_available_predicates(self, names: set):
        self._available_predicates = names

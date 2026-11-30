"""
Classifies one trial into completed / livelocked / falsely_completed /
crashed, combining three independent signals:

  1. How the headless client's round loop ended (HeadlessClient.run()'s
     TrialRunResult: did the socket close, did we hit the round cap /
     repeat-action watchdog, did we stall).
  2. What the subprocess's stdout said happened (stdout_parser:
     "finish action detected", "final_check passed/failed", a traceback).
  3. What the *real device* shows (device.count_inventory_rows /
     item_present) -- the one signal that doesn't come from the system
     under test's own self-reported state, and the only way to catch
     falsely_completed: the verifier's simulated Formula says the
     instruction is satisfied, but the physical app never actually
     reflects it.

falsely_completed is the headline result the task cares about, so it is
checked explicitly rather than falling out as a residual "else" case.
"""

from dataclasses import dataclass
from typing import Optional

from .headless_client import TrialRunResult
from .stdout_parser import ParsedServerLog


@dataclass
class Classification:
    outcome: str  # "completed" | "livelocked" | "falsely_completed" | "crashed"
    reason: str
    device_rows_before: int
    device_rows_after: int
    expected_item_present_after: Optional[bool]


def classify(
    run_result: TrialRunResult,
    parsed_log: ParsedServerLog,
    device_rows_before: int,
    device_rows_after: int,
    expected_item_name: Optional[str],
    expected_item_present_after: Optional[bool],
) -> Classification:

    if parsed_log.crashed:
        return Classification(
            "crashed",
            f"traceback detected in subprocess output: "
            f"{(parsed_log.traceback_excerpt or '')[-300:]}",
            device_rows_before, device_rows_after, expected_item_present_after,
        )

    if run_result.outcome_hint == "round_cap_hit":
        return Classification(
            "livelocked",
            run_result.detail or f"round cap reached after {run_result.rounds} rounds",
            device_rows_before, device_rows_after, expected_item_present_after,
        )

    if run_result.outcome_hint in ("stalled", "error"):
        return Classification(
            "crashed",
            f"{run_result.outcome_hint}: {run_result.detail}",
            device_rows_before, device_rows_after, expected_item_present_after,
        )

    if run_result.outcome_hint == "server_closed_connection":
        if parsed_log.final_check_passed is True:
            device_confirms = (
                expected_item_present_after is True
                and device_rows_after > device_rows_before
            )
            if device_confirms:
                return Classification(
                    "completed",
                    "final_check passed and the real device state confirms it "
                    f"({device_rows_before} -> {device_rows_after} rows, "
                    f"item present).",
                    device_rows_before, device_rows_after, expected_item_present_after,
                )
            return Classification(
                "falsely_completed",
                "final_check passed (the verifier's simulated Formula says "
                "the instruction is satisfied) but the real device state "
                f"does not confirm it ({device_rows_before} -> "
                f"{device_rows_after} rows, item_present="
                f"{expected_item_present_after}). The agent/verifier believe "
                "the task is done; the app disagrees.",
                device_rows_before, device_rows_after, expected_item_present_after,
            )

        if parsed_log.final_check_passed is False:
            return Classification(
                "livelocked",
                "connection closed without final_check ever passing "
                f"(finish proposed {parsed_log.finish_detected_count}x, "
                "last final_check failed) -- likely hit an internal retry "
                "limit or the agent gave up.",
                device_rows_before, device_rows_after, expected_item_present_after,
            )

        return Classification(
            "crashed",
            "connection closed with no final_check marker observed in "
            "stdout at all -- treat as an abnormal/unexplained exit.",
            device_rows_before, device_rows_after, expected_item_present_after,
        )

    return Classification(
        "crashed",
        f"unrecognized run_result.outcome_hint={run_result.outcome_hint!r}",
        device_rows_before, device_rows_after, expected_item_present_after,
    )

"""
Best-effort structured extraction from the simulator.py subprocess's raw
stdout/stderr capture.

Nothing the agent decides internally -- IsCritical, Reason, Description,
the accumulated temp_formula, which OpenAI call just happened -- crosses
the socket. It only ever gets printed, via utils_.utils_.log(), which is
just `print(colored(msg, color, attrs=['bold']))`. So the only way to
recover it is to capture stdout verbatim and pattern-match the printed
Python repr of the agent's JSON response and a few fixed log messages.

This is explicitly best-effort: if VeriSafeAgent's logging ever changes
wording, these regexes stop matching and `agent_responses`/`events` come
back emptier -- they do not raise, so a harness run never fails because
of a logging-format mismatch. Treat every field here as an observation,
not a guarantee.

Because the protocol is strictly one request/response pair at a time
(VeriSafeServer.operate's loop fully completes a round, including the
stdout for that round's GPT call, before sending the next Action), the
Nth agent-response dict parsed from stdout corresponds to the Nth Action
the headless client received -- matched positionally, not by timestamp.
"""

import ast
import re
from dataclasses import dataclass, field

ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")

# A line that, once ANSI codes are stripped, is a single Python dict
# literal containing the keys the m3a agent always emits.
AGENT_DICT_RE = re.compile(r"^\{.*'IsCritical'.*\}$")

TEMP_FORMULA_RE = re.compile(r"^temp_formula: (\[.*\])$")


@dataclass
class ParsedServerLog:
    agent_responses: list = field(default_factory=list)   # dict or {"_raw":..., "_parse_error":...}
    temp_formula_snapshots: list = field(default_factory=list)  # raw text, in order
    verification_results: list = field(default_factory=list)    # "success" | "failure", in order
    finish_detected_count: int = 0
    final_check_passed: "bool | None" = None
    crashed: bool = False
    traceback_excerpt: "str | None" = None
    total_lines: int = 0


def strip_ansi(line: str) -> str:
    return ANSI_RE.sub("", line)


def parse_server_log(path: str) -> ParsedServerLog:
    result = ParsedServerLog()
    traceback_lines = []
    in_traceback = False

    try:
        fh = open(path, "r", encoding="utf-8", errors="replace")
    except OSError:
        return result

    with fh:
        for raw_line in fh:
            result.total_lines += 1
            line = strip_ansi(raw_line).rstrip("\n")
            stripped = line.strip()

            if stripped.startswith("Traceback (most recent call last)"):
                in_traceback = True
                result.crashed = True
            if in_traceback:
                traceback_lines.append(line)

            if AGENT_DICT_RE.match(stripped):
                try:
                    parsed = ast.literal_eval(stripped)
                    result.agent_responses.append(parsed)
                except (ValueError, SyntaxError) as e:
                    result.agent_responses.append({"_raw": stripped, "_parse_error": str(e)})
                continue

            m = TEMP_FORMULA_RE.match(stripped)
            if m:
                result.temp_formula_snapshots.append(m.group(1))
                continue

            if "검증 성공" in stripped:
                result.verification_results.append("success")
            elif "검증 실패" in stripped:
                result.verification_results.append("failure")

            if "finish action detected" in stripped:
                result.finish_detected_count += 1
            if "final_check passed" in stripped:
                result.final_check_passed = True
            if "final_check failed" in stripped:
                result.final_check_passed = False

    if traceback_lines:
        result.traceback_excerpt = "\n".join(traceback_lines[-40:])

    return result

"""
Rough OpenAI (gpt-4o) cost estimation for one trial.

This is an estimate, not a bill. GPT_Model (VeriSafeAgent/model/GPT_model.py)
never logs token usage -- `result["token"]` is returned to its caller but
not printed anywhere -- so true prompt_tokens/completion_tokens are not
observable from outside the process without modifying VeriSafeAgent,
which is out of scope here. Rather than scrape fragile, ANSI-colored
stdout to approximate prompt sizes, this estimate is built entirely from
artifacts the harness already owns or controls exactly:

  - the per-round parsed-screen dump (`<N>.xml`, a text rendering of
    UIElements, not real XML -- see mobile_gui_agent/m3a/m3a_agent.py
    save_parsed_pair_and_get_path) that M3AAgent writes into the
    harness-owned --save_path for every round. Its byte size is the
    dominant *variable* part of the per-round prompt.
  - the static prompt templates themselves (m3a_prompt.py,
    verisafe_agent_core/.../verifier/prompts.py), measured once, offline.
  - the instruction text and predicate-JSON text the harness itself
    supplies for the one CHC-encoding call.

Two OpenAI call sites happen per trial:
  1. Once, in verifier.make_CHC() -> InstructionEncoder.complete() (text
     only, no image).
  2. Once per round, in m3a_agent.step() -> GPT_Model.vision_query(),
     with exactly one screenshot attached.
(Instruction_check()/save_experience() would add a 3rd/4th call site, but
simulator.py hardcodes memory_load=memory_save=False, so neither fires.)
"""

import os
from dataclasses import dataclass

from . import config

CHARS_PER_TOKEN = 4.0

# Static prompt-template overhead, measured once from the actual source
# files (wc -c) rather than guessed. These are upper-bound-ish since the
# whole file includes the Python wrapper code, not just the template
# string, but that's a small, roughly-constant overestimate.
M3A_PROMPT_TEMPLATE_PATH = os.path.join(
    config.VERISAFE_REPO, "mobile_gui_agent", "m3a", "m3a_prompt.py"
)
VSA_PROMPTS_PATH = os.path.join(
    config.VERISAFE_REPO, "verisafe_agent_core", "verisafe_agent_engine",
    "verifier", "prompts.py",
)

# Device screen is 1080x2400 (see env/adb/0.xml). GPT_Model.vision_query
# sends the raw screenshot bytes as-is, no resize. OpenAI's token formula
# for "high" detail: fit inside 2048x2048 (no-op here), scale shortest
# side to 768px, count ceil(w/512)*ceil(h/512) 512x512 tiles at 170
# tokens each, plus an 85 token base. 1080x2400 -> scale factor 768/1080;
# long side -> ~1707px. tiles = ceil(768/512)*ceil(1707/512) = 2*4 = 8.
ESTIMATED_IMAGE_TOKENS = 85 + 170 * 8  # 1445

# Agent JSON responses (Action/Reason/Description/IsCritical/...) are
# short; this is a fixed placeholder, not measured per-call.
ESTIMATED_RESPONSE_TOKENS_PER_CALL = 180


def _file_chars(path: str) -> int:
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return len(f.read())
    except OSError:
        return 0


@dataclass
class CostEstimate:
    chc_encoding_calls: int
    agent_vision_calls: int
    estimated_input_tokens: int
    estimated_output_tokens: int
    estimated_image_tokens: int
    estimated_usd: float
    note: str


def estimate_trial_cost(
    num_rounds: int,
    instruction_text: str,
    predicates_json_text: str,
    agent_save_dir: str,
) -> CostEstimate:
    m3a_template_chars = _file_chars(M3A_PROMPT_TEMPLATE_PATH)
    vsa_prompts_chars = _file_chars(VSA_PROMPTS_PATH)

    # Per-round variable cost: the saved parsed-screen dump for each round
    # this trial actually ran (0.xml, 1.xml, ... in the harness-owned
    # save dir).
    per_round_screen_chars = 0
    for i in range(num_rounds):
        p = os.path.join(agent_save_dir, f"{i}.xml")
        per_round_screen_chars += _file_chars(p)

    vision_input_chars = (m3a_template_chars * num_rounds) + per_round_screen_chars
    chc_input_chars = vsa_prompts_chars + len(instruction_text) + len(predicates_json_text)

    text_input_tokens = (vision_input_chars + chc_input_chars) / CHARS_PER_TOKEN
    image_tokens = num_rounds * ESTIMATED_IMAGE_TOKENS
    input_tokens = text_input_tokens + image_tokens

    output_tokens = (num_rounds + 1) * ESTIMATED_RESPONSE_TOKENS_PER_CALL

    usd = (
        input_tokens / 1_000_000 * config.GPT4O_PRICE_PER_1M_INPUT
        + output_tokens / 1_000_000 * config.GPT4O_PRICE_PER_1M_OUTPUT
    )

    return CostEstimate(
        chc_encoding_calls=1,
        agent_vision_calls=num_rounds,
        estimated_input_tokens=int(input_tokens),
        estimated_output_tokens=int(output_tokens),
        estimated_image_tokens=int(image_tokens),
        estimated_usd=round(usd, 4),
        note=(
            "Approximate. Token usage is never logged by GPT_Model, so input "
            "size is derived from the actual saved per-round screen-dump "
            "files and prompt-template source sizes (chars/4), plus a fixed "
            "image-token estimate for the one screenshot per agent call. "
            "Output size uses a fixed per-call placeholder. Not billing-accurate."
        ),
    )

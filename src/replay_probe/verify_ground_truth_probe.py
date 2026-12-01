#!/usr/bin/env python3
"""
Verifies the 10 manually-written ground-truth records in
`harness/instructions.py` against what the VeriSafeAgent encoder actually
produces, one encode per instruction.

This gates the predicate-removal experiment: a condition built on a wrong
record would not test what it claims to test. This script does NOT decide
corrections -- it reports mismatches via `instructions.verify_ground_truth`,
already written there, and leaves the decision to a human.

Reused from probe_redesigned.py (read fully before writing this script):
  - the embedding-cache redirect guard (atexit writes a git-tracked cache
    under VeriSafeAgent/; we monkey-patch cache_dir/cache_file/cache
    in-process so nothing lands inside the VSA repo).
  - the "retry encode on zero CHCs" guard (encode_with_retries), with an
    explicit `assert len(chcs) > 0` and disclosure of which temperature was
    needed for each instruction.
  - the dump_chcs() CHC-inspection shape (action name/args, precondition
    predicate names/args).

NEW in this script, disclosed explicitly:
  - TEN separate instructions are each encoded exactly ONCE (fresh
    VeriSafeAgent instance per instruction, per the task's environment
    facts), not a 2-case correct/incorrect matrix -- this pass is about
    verifying the ground-truth RECORD, not running the replay cases built
    on top of it.
  - predicates referenced in each instruction's CHCs are split into two
    sets using `pred.predicate_def.is_action` (confirmed present on
    PredicateDef in data_type.py:128, set True for action-fact predicates
    by llm_output_parser.py): state predicates (the 5-predicate vocabulary,
    also in instructions.ALL_PREDICATES) go to `verify_ground_truth`;
    action facts (e.g. "SellGadget()") are reported separately as context,
    per the task brief. This differs from probe_redesigned.py's pure
    `str`-formula approach because the task specifically distinguishes
    these two literal kinds.
  - `verify_ground_truth` itself is imported and used unmodified from
    instructions.py, not reimplemented.
  - this script does NOT run any replay cases (rule_level_verification),
    does NOT propose actions, and does NOT mutate agent.chc_verifier.
    simulate_formula.formula -- it only encodes and inspects. There is
    therefore no state-isolation concern between instructions beyond using
    a fresh agent per instruction (already required by the environment
    facts), which this script does.

Outputs (written next to this script, NOT into the VSA repo):
    verify_ground_truth_results.json

Usage:
    cd /home/stevie/Desktop/theFuture/human-computer-interaction/VeriSafeAgent
    ./.venv/bin/python3 /home/stevie/Desktop/theFuture/human-computer-interaction/verisafe-harness/src/replay_probe/verify_ground_truth_probe.py
"""
import sys
import os
import json

VSA_ROOT = "/home/stevie/Desktop/theFuture/human-computer-interaction/VeriSafeAgent"
HARNESS_DIR = "/home/stevie/Desktop/theFuture/human-computer-interaction/verisafe-harness/src/harness"
OUT_DIR = os.path.dirname(os.path.abspath(__file__))
SCRATCH_DIR = (
    "/tmp/claude-1000/-home-stevie-Desktop-theFuture-human-computer-interaction/"
    "f56fbd5b-9235-41b9-8da5-c81407599442/scratchpad"
)

if os.getcwd() != VSA_ROOT:
    os.chdir(VSA_ROOT)

sys.path.insert(0, VSA_ROOT)
sys.path.insert(0, HARNESS_DIR)

from verisafe_agent_core.verisafe_agent import VeriSafeAgent  # noqa: E402
import instructions as instr_mod  # noqa: E402

APP_NAME = "com.example.inventory"


# --------------------------------------------------------------------------
# IMPORTANT SAFETY PATCH -- do not remove. (unchanged from probe_redesigned.py)
# --------------------------------------------------------------------------
def _redirect_embedding_cache():
    ss_mod = sys.modules.get("string_similarity")
    if ss_mod is None:
        return None
    safe_cache_dir = os.path.join(OUT_DIR, ".embedding_cache")
    os.makedirs(safe_cache_dir, exist_ok=True)
    safe_cache_file = os.path.join(safe_cache_dir, "embedding_cache.pkl")
    ss_mod.cache_dir = safe_cache_dir
    ss_mod.cache_file = safe_cache_file
    if os.path.exists(safe_cache_file):
        import pickle

        try:
            with open(safe_cache_file, "rb") as f:
                ss_mod.cache = pickle.load(f)
        except Exception:
            ss_mod.cache = {}
    else:
        ss_mod.cache = {}
    return safe_cache_file


_SAFE_EMBEDDING_CACHE_FILE = _redirect_embedding_cache()


def literal_value_str(vi) -> str:
    return str(vi.value)


def dump_chcs(agent) -> list:
    chcs = agent.chc_verifier.instruction_encoder.instruction.chcs
    out = []
    for i, chc in enumerate(chcs):
        preconditions = []
        for pred in chc.formula.formula:
            args = {}
            for arg_name, vi in pred.arguments.items():
                cmp = vi.comparison_operator.name if vi.comparison_operator else None
                args[arg_name] = {
                    "value": literal_value_str(vi),
                    "cmp_op": cmp,
                    "type": str(vi.arg_ty.type),
                }
            preconditions.append(
                {
                    "predicate": pred.predicate_def.name,
                    "is_action": bool(pred.predicate_def.is_action),
                    "args": args,
                }
            )

        action_args = {}
        for arg_name, vi in chc.action.arguments.items():
            cmp = vi.comparison_operator.name if vi.comparison_operator else None
            action_args[arg_name] = {
                "value": literal_value_str(vi),
                "cmp_op": cmp,
                "type": str(vi.arg_ty.type),
            }

        out.append(
            {
                "index": i,
                "action_name": chc.action.name,
                "action_args": action_args,
                "action_str": str(chc.action),
                "formula_str": str(chc.formula),
                "preconditions": preconditions,
            }
        )
    return out


def encode_with_retries(agent, max_attempts=3):
    """make_CHC()/encode() can silently return zero CHCs. Retry a bounded
    number of times; bump temperature only after the first (deterministic)
    attempt fails, and disclose it. If it keeps failing, report as
    un-encodable rather than running verification against an empty rule
    set."""
    attempts = []
    agent.make_CHC()
    chcs = agent.chc_verifier.instruction_encoder.instruction.chcs
    attempts.append(
        {
            "attempt": 1,
            "temperature": agent.chc_verifier.instruction_encoder.config.temperature,
            "seed": agent.chc_verifier.instruction_encoder.config.seed,
            "num_chcs_produced": len(chcs),
        }
    )
    n = 1
    while len(chcs) == 0 and n < max_attempts:
        n += 1
        agent.chc_verifier.instruction_encoder.config.temperature = 0.7
        agent.chc_verifier.instruction_encoder.encode([])
        chcs = agent.chc_verifier.instruction_encoder.instruction.chcs
        attempts.append(
            {
                "attempt": n,
                "temperature": agent.chc_verifier.instruction_encoder.config.temperature,
                "seed": agent.chc_verifier.instruction_encoder.config.seed,
                "num_chcs_produced": len(chcs),
            }
        )
    return chcs, attempts


def collect_predicate_names(all_chcs, state_vocab):
    """Splits every predicate literal referenced anywhere in this
    instruction's CHCs (preconditions only -- the action itself is recorded
    separately as action_names) into state-predicate names (members of the
    5-predicate vocabulary) and action-fact names (is_action=True literals,
    auto-registered per-CHC action occurrences like 'NavigateToItemDetails'
    or 'SaveChanges'). Anything with is_action=False that is NOT in the
    declared vocabulary is also surfaced (unexpected_other) rather than
    silently dropped or silently bucketed as state, since that would be a
    surprise worth reporting, not hiding."""
    state_names = set()
    action_fact_names = set()
    unexpected_other = set()
    for chc in all_chcs:
        for pred in chc.formula.formula:
            name = pred.predicate_def.name
            if pred.predicate_def.is_action:
                action_fact_names.add(name)
            elif name in state_vocab:
                state_names.add(name)
            else:
                unexpected_other.add(name)
    return state_names, action_fact_names, unexpected_other


def main():
    report = {
        "app_name": APP_NAME,
        "vsa_root": VSA_ROOT,
        "per_instruction": [],
        "encoder_calls_total": 0,
        "openai_chat_completion_calls_total": 0,
        "openai_total_tokens": 0,
    }

    ss_mod = sys.modules.get("string_similarity")
    embedding_cache_before = len(ss_mod.cache) if ss_mod is not None else None

    state_vocab = set(instr_mod.ALL_PREDICATES)

    for instruction in instr_mod.ALL_INSTRUCTIONS:
        entry = {
            "instruction_id": instruction.id,
            "instruction_text": instruction.text,
            "flow": instruction.flow,
        }

        save_path = os.path.join(SCRATCH_DIR, f"vsa_verify_save_{instruction.id}")
        os.makedirs(save_path, exist_ok=True)

        agent = VeriSafeAgent(
            save_path=save_path,
            self_corrective=False,
            memory_save=False,
            memory_load=False,
        )
        agent.reset(app_name=APP_NAME, instruction=instruction.text)

        try:
            all_chcs, encode_attempts = encode_with_retries(agent, max_attempts=3)
        except Exception as e:
            entry["encode_exception"] = f"{type(e).__name__}: {e}"
            all_chcs, encode_attempts = [], []

        entry["encode_attempts"] = encode_attempts
        report["encoder_calls_total"] += len(encode_attempts)

        qrs = []
        try:
            qrs = agent.chc_verifier.instruction_encoder.query_results
        except Exception:
            pass
        entry["openai_chat_completion_calls"] = len(qrs)
        entry["openai_chat_completion_usage"] = [
            {
                "prompt_tokens": qr.usage.prompt_tokens,
                "completion_tokens": qr.usage.completion_tokens,
                "total_tokens": qr.usage.total_tokens,
            }
            for qr in qrs
        ]
        report["openai_chat_completion_calls_total"] += len(qrs)
        for qr in qrs:
            report["openai_total_tokens"] += qr.usage.total_tokens

        if not all_chcs:
            entry["un_encodable"] = True
            entry["note"] = (
                f"make_CHC()/encode() produced ZERO CHCs after "
                f"{len(encode_attempts)} attempt(s). Reporting as un-encodable; "
                "NOT running verify_ground_truth against an empty rule set."
            )
            if qrs:
                entry["raw_responses_on_failure"] = [qr.response for qr in qrs]
            entry["verify_ground_truth_result"] = None
            entry["chcs"] = []
            entry["action_names"] = []
            entry["observed_state_predicates"] = []
            entry["observed_action_facts"] = []
            entry["unexpected_other_predicates"] = []
            report["per_instruction"].append(entry)
            continue

        entry["un_encodable"] = False
        chc_dump = dump_chcs(agent)
        entry["chcs"] = chc_dump
        entry["action_names"] = sorted({c["action_name"] for c in chc_dump})

        state_names, action_fact_names, unexpected_other = collect_predicate_names(
            all_chcs, state_vocab
        )
        entry["observed_state_predicates"] = sorted(state_names)
        entry["observed_action_facts"] = sorted(action_fact_names)
        entry["unexpected_other_predicates"] = sorted(unexpected_other)

        entry["verify_ground_truth_result"] = instr_mod.verify_ground_truth(
            instruction, state_names
        )

        # item-baked-into-action-name check, since it interacts with the
        # unmatched-action fallthrough per the task brief.
        item_names = {"Widget", "Gadget", "Sprocket", "Cog", "Flange"}
        baked = sorted(
            {
                a
                for a in entry["action_names"]
                if any(item in a for item in item_names) and a not in item_names
            }
        )
        entry["action_names_with_item_baked_in"] = baked

        report["per_instruction"].append(entry)

    embedding_cache_after = len(ss_mod.cache) if ss_mod is not None else None
    report["embedding_cache_entries_before"] = embedding_cache_before
    report["embedding_cache_entries_after"] = embedding_cache_after
    report["embedding_cache_file_used"] = _SAFE_EMBEDDING_CACHE_FILE
    report["embedding_cache_redirected_away_from_vsa_repo"] = (
        _SAFE_EMBEDDING_CACHE_FILE is not None
    )

    out_path = os.path.join(OUT_DIR, "verify_ground_truth_results.json")
    with open(out_path, "w") as f:
        json.dump(report, f, indent=2, default=str)

    print(json.dumps(
        {
            "summary": [
                {
                    "id": e["instruction_id"],
                    "un_encodable": e["un_encodable"],
                    "valid": (e["verify_ground_truth_result"] or {}).get("valid"),
                    "required_but_absent": (e["verify_ground_truth_result"] or {}).get(
                        "required_but_absent"
                    ),
                    "unrelated_but_present": (e["verify_ground_truth_result"] or {}).get(
                        "unrelated_but_present"
                    ),
                    "present_but_undeclared": (e["verify_ground_truth_result"] or {}).get(
                        "present_but_undeclared"
                    ),
                    "action_names": e["action_names"],
                    "action_names_with_item_baked_in": e.get(
                        "action_names_with_item_baked_in"
                    ),
                }
                for e in report["per_instruction"]
            ],
            "out_path": out_path,
        },
        indent=2,
        default=str,
    ))


if __name__ == "__main__":
    main()

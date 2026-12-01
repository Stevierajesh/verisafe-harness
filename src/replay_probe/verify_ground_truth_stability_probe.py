#!/usr/bin/env python3
"""
Repeats the single-sample ground-truth verification pass
(`verify_ground_truth_probe.py`) FIVE times each for the four instructions
whose single-sample results were in doubt or inconsistent with their
flow-siblings:

  - INS-02 "Change the price of Gadget to 12.50" -- single sample produced
    only 2 CHCs with no InventoryAction, unlike its flow-siblings INS-01/03/04
    which all produced a 3-CHC chain with InventoryAction.
  - INS-04 "Change the quantity of Gadget to 3" -- a quantity *reduction*,
    single sample showed a normal edit chain (not a Sell). Does that hold?
  - INS-09 "Add a new item named Cog ..." -- single sample gave
    SaveNewItem -> ItemAdded -> Done (3 CHCs).
  - INS-10 "Add a new item named Flange ..." -- same flow/shape as INS-09,
    single sample gave CreateItem -> Done (2 CHCs). Is the topology
    difference between INS-09 and INS-10 stable per-instruction, or does
    each vary run to run?

This is NOT a new approach -- it is verify_ground_truth_probe.py's logic
(encode_with_retries, dump_chcs, collect_predicate_names, the embedding-cache
redirect guard, verify_ground_truth usage) run N=5 times per instruction
instead of once, with a FRESH VeriSafeAgent instance for every single encode
(20 fresh agents total), per the task's environment facts. Temperature is
pinned at 0.0 and seed at 42 for every one of the 20 deterministic attempts;
the only deviation permitted is the existing zero-CHC retry escalation to
temperature=0.7, which is disclosed per-sample via `encode_attempts` exactly
as in the original script.

Outputs (written next to this script, NOT into the VSA repo, NOT overwriting
any existing probe*.py or *results*.json):
    verify_ground_truth_stability_results.json

Usage:
    cd /home/stevie/Desktop/theFuture/human-computer-interaction/VeriSafeAgent
    ./.venv/bin/python3 /home/stevie/Desktop/theFuture/human-computer-interaction/verisafe-harness/src/replay_probe/verify_ground_truth_stability_probe.py
"""
import sys
import os
import json
import time

VSA_ROOT = "/home/stevie/Desktop/theFuture/human-computer-interaction/VeriSafeAgent"
HARNESS_DIR = "/home/stevie/Desktop/theFuture/human-computer-interaction/verisafe-harness/src/harness"
OUT_DIR = os.path.dirname(os.path.abspath(__file__))
SCRATCH_DIR = (
    "/tmp/claude-1000/-home-stevie-Desktop-theFuture-human-computer-interaction/"
    "f56fbd5b-9235-41b9-8da5-c81407599442/scratchpad"
)

N_SAMPLES = 5
# Overridable so a second batch cannot silently overwrite the first:
#   VSA_TARGETS="INS-01,INS-03" VSA_OUT="..._batch2.json" python <this>
TARGET_INSTRUCTION_IDS = [
    s.strip()
    for s in os.environ.get(
        "VSA_TARGETS", "INS-02,INS-04,INS-09,INS-10"
    ).split(",")
    if s.strip()
]
MAX_CONSECUTIVE_ERRORS = 3

if os.getcwd() != VSA_ROOT:
    os.chdir(VSA_ROOT)

sys.path.insert(0, VSA_ROOT)
sys.path.insert(0, HARNESS_DIR)

from verisafe_agent_core.verisafe_agent import VeriSafeAgent  # noqa: E402
import instructions as instr_mod  # noqa: E402

APP_NAME = "com.example.inventory"


# --------------------------------------------------------------------------
# IMPORTANT SAFETY PATCH -- unchanged from verify_ground_truth_probe.py.
# Redirects string_similarity's atexit-flushed embedding cache away from the
# git-tracked file inside VeriSafeAgent/, so repeating this probe 20x cannot
# dirty that repo's git status.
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
    number of times; bump temperature only after the first (deterministic,
    temperature=0.0/seed=42) attempt fails, and disclose it per-attempt. A
    zero-CHC first attempt is itself a stability data point and is recorded
    (not silently retried-and-hidden) via the returned `attempts` list."""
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
    """Splits every predicate literal referenced anywhere in this sample's
    CHCs into state-predicate names (the 5-predicate vocabulary) and
    action-fact names (is_action=True, auto-registered zero-arg action facts
    like 'SaveChanges()' or 'NavigateToItemEdit()'). Anything is_action=False
    not in the declared vocabulary is surfaced separately rather than
    silently dropped or silently bucketed as state."""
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


def run_one_sample(instruction, sample_index, state_vocab, consecutive_errors):
    entry = {
        "instruction_id": instruction.id,
        "instruction_text": instruction.text,
        "flow": instruction.flow,
        "sample_index": sample_index,
    }

    save_path = os.path.join(
        SCRATCH_DIR, f"vsa_stability_{instruction.id}_s{sample_index}"
    )
    os.makedirs(save_path, exist_ok=True)

    # Fresh agent instance for this single encode -- required so that no
    # state (memory, prior CHCs, embedding lookups tied to instance state)
    # carries between the 20 samples.
    agent = VeriSafeAgent(
        save_path=save_path,
        self_corrective=False,
        memory_save=False,
        memory_load=False,
    )
    agent.reset(app_name=APP_NAME, instruction=instruction.text)

    try:
        all_chcs, encode_attempts = encode_with_retries(agent, max_attempts=3)
        consecutive_errors = 0
    except Exception as e:
        entry["encode_exception"] = f"{type(e).__name__}: {e}"
        all_chcs, encode_attempts = [], []
        consecutive_errors += 1

    entry["encode_attempts"] = encode_attempts
    entry["num_encoder_calls"] = len(encode_attempts)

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
    entry["openai_total_tokens"] = sum(qr.usage.total_tokens for qr in qrs)

    if not all_chcs:
        entry["un_encodable"] = True
        entry["zero_chcs"] = True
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
        return entry, consecutive_errors

    entry["un_encodable"] = False
    entry["zero_chcs"] = False
    chc_dump = dump_chcs(agent)
    entry["chcs"] = chc_dump
    entry["action_names"] = sorted({c["action_name"] for c in chc_dump})
    entry["chain_length"] = len(chc_dump)
    # chain topology = the ordered sequence of action names (what each CHC's
    # action is), which is how the task frames "topology": e.g.
    # ["SaveNewItem", "ItemAdded", "Done"] vs ["CreateItem", "Done"].
    entry["action_chain_ordered"] = [c["action_name"] for c in chc_dump]

    state_names, action_fact_names, unexpected_other = collect_predicate_names(
        all_chcs, state_vocab
    )
    entry["observed_state_predicates"] = sorted(state_names)
    entry["observed_action_facts"] = sorted(action_fact_names)
    entry["unexpected_other_predicates"] = sorted(unexpected_other)

    entry["verify_ground_truth_result"] = instr_mod.verify_ground_truth(
        instruction, state_names
    )

    item_names = {"Widget", "Gadget", "Sprocket", "Cog", "Flange"}
    baked = sorted(
        {
            a
            for a in entry["action_names"]
            if any(item in a for item in item_names) and a not in item_names
        }
    )
    entry["action_names_with_item_baked_in"] = baked

    return entry, consecutive_errors


def main():
    report = {
        "app_name": APP_NAME,
        "vsa_root": VSA_ROOT,
        "n_samples_per_instruction": N_SAMPLES,
        "target_instruction_ids": TARGET_INSTRUCTION_IDS,
        "samples": [],
        "encoder_calls_total": 0,
        "openai_chat_completion_calls_total": 0,
        "openai_total_tokens": 0,
    }

    ss_mod = sys.modules.get("string_similarity")
    embedding_cache_before = len(ss_mod.cache) if ss_mod is not None else None

    state_vocab = set(instr_mod.ALL_PREDICATES)

    target_instructions = [
        instr for instr in instr_mod.ALL_INSTRUCTIONS if instr.id in TARGET_INSTRUCTION_IDS
    ]
    assert len(target_instructions) == len(TARGET_INSTRUCTION_IDS), (
        f"expected {TARGET_INSTRUCTION_IDS}, found "
        f"{[i.id for i in target_instructions]}"
    )

    consecutive_errors = 0

    for instruction in target_instructions:
        for sample_index in range(1, N_SAMPLES + 1):
            t0 = time.time()
            entry, consecutive_errors = run_one_sample(
                instruction, sample_index, state_vocab, consecutive_errors
            )
            entry["wall_seconds"] = round(time.time() - t0, 2)

            report["samples"].append(entry)
            report["encoder_calls_total"] += entry.get("num_encoder_calls", 0)
            report["openai_chat_completion_calls_total"] += entry.get(
                "openai_chat_completion_calls", 0
            )
            report["openai_total_tokens"] += entry.get("openai_total_tokens", 0)

            print(
                f"[{instruction.id} sample {sample_index}/{N_SAMPLES}] "
                f"chain={entry.get('action_chain_ordered')} "
                f"state_preds={entry.get('observed_state_predicates')} "
                f"valid={(entry.get('verify_ground_truth_result') or {}).get('valid')} "
                f"zero_chcs={entry.get('zero_chcs')}"
            )

            if consecutive_errors >= MAX_CONSECUTIVE_ERRORS:
                report["aborted_due_to_repeated_errors"] = True
                report["abort_reason"] = (
                    f"{consecutive_errors} consecutive encode exceptions; "
                    "stopping per task constraint (same error recurring 3x)."
                )
                print("ABORTING: 3 consecutive encode exceptions. See report.")
                break
        else:
            continue
        break

    embedding_cache_after = len(ss_mod.cache) if ss_mod is not None else None
    report["embedding_cache_entries_before"] = embedding_cache_before
    report["embedding_cache_entries_after"] = embedding_cache_after
    report["embedding_cache_file_used"] = _SAFE_EMBEDDING_CACHE_FILE
    report["embedding_cache_redirected_away_from_vsa_repo"] = (
        _SAFE_EMBEDDING_CACHE_FILE is not None
    )

    out_path = os.path.join(
        OUT_DIR,
        os.environ.get("VSA_OUT", "verify_ground_truth_stability_results.json"),
    )
    with open(out_path, "w") as f:
        json.dump(report, f, indent=2, default=str)

    print(f"\nWrote {out_path}")
    print(f"Total encoder calls: {report['encoder_calls_total']}")
    print(f"Total OpenAI chat completion calls: {report['openai_chat_completion_calls_total']}")
    print(f"Total OpenAI tokens: {report['openai_total_tokens']}")


if __name__ == "__main__":
    main()

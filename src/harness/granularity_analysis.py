"""Deterministic finite-state predicate-granularity analysis (Step 6 M3)."""

from dataclasses import asdict
from decimal import Decimal
import json
import time

from granularity_model import (
    InventoryState, StoredRow, authorized, feasible,
)
from granularity_projection import (
    accumulated_observation, canonical_hash, numeric_projection_errors,
    PROJECTIONS, validate_vocabulary,
)


MODEL_ID = "inventory-finite-state-v1"
MODEL_VERSION = "m3-v1"
PROJECTION_VERSION = "accumulated-retained-state-v1"


def _json_value(value):
    if isinstance(value, Decimal):
        return format(value, ".2f")
    if isinstance(value, tuple):
        return [_json_value(v) for v in value]
    if isinstance(value, list):
        return [_json_value(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _json_value(v) for k, v in value.items()}
    return value


def serialize_state(state):
    return _json_value(asdict(state))


def deserialize_state(raw):
    """Rebuild the typed raw state used for independent witness validation."""
    rows = tuple(StoredRow(
        int(r["item_id"]), str(r["name"]), Decimal(str(r["price"])), int(r["quantity"])
    ) for r in raw["rows"])
    return InventoryState(
        selected_item_id=raw["selected_item_id"], rows=rows,
        screen=raw.get("screen", "ItemDetails"),
        pending_target_id=raw.get("pending_target_id"),
        pending_price=(Decimal(str(raw["pending_price"])) if raw.get("pending_price") is not None else None),
        pending_quantity=raw.get("pending_quantity"), form_mode=raw.get("form_mode"),
        form_valid=raw.get("form_valid"), confirmation_accepted=raw.get("confirmation_accepted"),
    )


def _canonical(value):
    return json.dumps(_json_value(value), sort_keys=True, separators=(",", ":"), allow_nan=False)


def _contract_hash(contract):
    return canonical_hash(asdict(contract))


def _flatten(value, prefix=""):
    if isinstance(value, dict):
        flattened = {}
        for key, item in value.items():
            flattened.update(_flatten(item, f"{prefix}.{key}" if prefix else str(key)))
        return flattened
    if isinstance(value, list):
        flattened = {}
        for index, item in enumerate(value):
            flattened.update(_flatten(item, f"{prefix}[{index}]"))
        return flattened
    return {prefix: value}


def _unknown(case_id, contract, projection_id, projection_hash, vocabulary_hash,
             reason, elapsed, feasible_count=0, class_count=0, model_hash=None,
             vocabulary_validation=None):
    if vocabulary_validation is None:
        vocabulary_validation = {"status": "not_checked" if vocabulary_hash else "not_supplied"}
    if vocabulary_validation["status"] == "valid":
        scope = "bounded finite model; supplied vocabulary compatibility checked"
    elif vocabulary_validation["status"] == "not_supplied":
        scope = "abstract finite model; independent of any supplied vocabulary"
    else:
        scope = "finite model; vocabulary compatibility not established"
    return {
        "status": "unknown", "case_id": case_id,
        "instruction_id": contract.instruction_id, "instruction_text": contract.text,
        "operation": contract.operation, "model_id": MODEL_ID,
        "model_version": MODEL_VERSION,
        "model_hash": model_hash or _contract_hash(contract),
        "projection_id": projection_id, "projection_version": PROJECTION_VERSION,
        "projection_hash": projection_hash,
        "vocabulary_hash": vocabulary_hash,
        "feasible_state_count": feasible_count,
        "observation_class_count": class_count,
        "elapsed_seconds": round(elapsed, 6), "scope": scope,
        "vocabulary_validation": vocabulary_validation,
        "reason": reason, "search_complete": False,
        "app_reachability_checked": False,
    }


def analyze(contract, states, projection_id, *, case_id=None, vocabulary=None,
            domain_complete=True, max_states=10000, timeout_seconds=5.0):
    """Group feasible callback states; never infer adequacy from truncated input."""
    started = time.monotonic()
    case_id = case_id or contract.instruction_id
    vocabulary_validation = {"status": "not_checked" if vocabulary is not None else "not_supplied"}
    if max_states < 1 or timeout_seconds <= 0:
        return _unknown(case_id, contract, projection_id, None, None,
                        "invalid resource bound", time.monotonic() - started,
                        vocabulary_validation=vocabulary_validation)
    spec = PROJECTIONS.get(projection_id)
    projection_hash = canonical_hash(spec) if spec is not None else None
    vocabulary_hash = canonical_hash(vocabulary) if vocabulary is not None else None
    if spec is None:
        return _unknown(case_id, contract, projection_id, None, vocabulary_hash,
                        "unknown projection", time.monotonic() - started)
    if vocabulary is not None:
        try:
            vocabulary_validation = validate_vocabulary(projection_id, vocabulary, contract)
        except Exception as exc:
            vocabulary_validation = {
                "status": "unknown",
                "reason": f"vocabulary validation failed: {type(exc).__name__}: {exc}",
            }
        if vocabulary_validation.get("status") != "valid":
            result = _unknown(
                case_id, contract, projection_id, projection_hash, vocabulary_hash,
                "supplied vocabulary is incompatible or could not be validated",
                time.monotonic() - started,
            )
            result["vocabulary_validation"] = vocabulary_validation
            result["scope"] = "supplied-vocabulary compatibility gate"
            return result
    if not domain_complete:
        # A witness found in a supplied subset is still conclusive; otherwise
        # this flag prevents a false adequate result.
        pass
    candidates = []
    truncated = False
    try:
        iterator = iter(states)
        while len(candidates) <= max_states:
            if time.monotonic() - started >= timeout_seconds:
                truncated = True
                break
            try:
                state = next(iterator)
            except StopIteration:
                break
            if len(candidates) == max_states:
                truncated = True
                break
            candidates.append(state)
        ordered = sorted(candidates, key=lambda s: _canonical(serialize_state(s)))
    except Exception as exc:
        return _unknown(case_id, contract, projection_id, projection_hash, vocabulary_hash,
                        f"invalid or incomplete state domain: {type(exc).__name__}: {exc}",
                        time.monotonic() - started,
                        vocabulary_validation=vocabulary_validation)
    model_hash = canonical_hash({
        "model_id": MODEL_ID, "contract": asdict(contract),
        "candidate_states": [serialize_state(state) for state in ordered],
        "domain_complete": domain_complete,
    })
    state_domain_hash = canonical_hash([serialize_state(state) for state in ordered])

    groups = {}
    feasible_count = 0
    examined = 0
    for state in ordered:
        if time.monotonic() - started >= timeout_seconds:
            truncated = True
            break
        examined += 1
        is_feasible, _ = feasible(state, contract)
        if not is_feasible:
            continue
        try:
            observation, error = accumulated_observation(state, contract, projection_id)
            if error:
                return _unknown(case_id, contract, projection_id, projection_hash,
                                vocabulary_hash, error, time.monotonic() - started,
                                feasible_count, len(groups), model_hash,
                                vocabulary_validation=vocabulary_validation)
            numeric_errors = numeric_projection_errors(observation)
            if numeric_errors:
                return _unknown(case_id, contract, projection_id, projection_hash,
                                vocabulary_hash, "; ".join(numeric_errors),
                                time.monotonic() - started, feasible_count, len(groups),
                                model_hash, vocabulary_validation=vocabulary_validation)
            key = _canonical(observation)
            groups.setdefault(key, []).append((state, authorized(state, contract), observation))
            feasible_count += 1
        except (NotImplementedError, KeyError, ValueError, TypeError) as exc:
            return _unknown(case_id, contract, projection_id, projection_hash,
                            vocabulary_hash, f"projection/oracle unsupported: {exc}",
                            time.monotonic() - started, feasible_count, len(groups),
                            model_hash, vocabulary_validation=vocabulary_validation)

    # Group and pair ordering are stable because both states and observations
    # have canonical JSON encodings.
    for key in sorted(groups):
        bucket = sorted(groups[key], key=lambda row: _canonical(serialize_state(row[0])))
        false_rows = [row for row in bucket if not row[1]]
        true_rows = [row for row in bucket if row[1]]
        if false_rows and true_rows:
            left, right = false_rows[0], true_rows[0]
            state1, auth1, obs1 = left
            state2, auth2, obs2 = right
            facts1, facts2 = serialize_state(state1), serialize_state(state2)
            flat1, flat2 = _flatten(facts1), _flatten(facts2)
            differences = sorted(k for k in flat1.keys() | flat2.keys()
                                 if flat1.get(k) != flat2.get(k))
            witness = {
                "state_1": facts1, "state_2": facts2,
                "observation_1": _json_value(obs1), "observation_2": _json_value(obs2),
                "authorization_1": auth1, "authorization_2": auth2,
                "differing_facts": differences,
                "suggested_distinction": differences,
                "validation": "pending",
            }
            result = {
                "status": "insufficient", "case_id": case_id,
                "instruction_id": contract.instruction_id, "instruction_text": contract.text,
                "operation": contract.operation, "model_id": MODEL_ID,
                "model_version": MODEL_VERSION, "model_hash": model_hash,
                "projection_id": projection_id, "projection_version": PROJECTION_VERSION,
                "projection_hash": projection_hash, "vocabulary_hash": vocabulary_hash,
                "state_domain_hash": state_domain_hash,
                "feasible_state_count": feasible_count,
                "observation_class_count": len(groups),
                "elapsed_seconds": round(time.monotonic() - started, 6),
                "scope": ("reviewed finite model with supplied vocabulary compatibility checked"
                          if vocabulary is not None else
                          "abstract finite model; independent of any supplied vocabulary"),
                "vocabulary_validation": vocabulary_validation or {"status": "not_supplied"},
                "reason": "one retained observation class contains opposite authorization decisions",
                "search_complete": not truncated and domain_complete,
                "domain_complete": domain_complete,
                "app_reachability_checked": False,
                "counterexample": witness,
            }
            witness["validation"] = validate_serialized_witness(
                result, contract, ordered, projection_id=projection_id, model_id=MODEL_ID,
            )
            return result

    if truncated:
        reason = "state or time resource limit reached before exhaustive search"
        return _unknown(case_id, contract, projection_id, projection_hash, vocabulary_hash,
                        reason, time.monotonic() - started, feasible_count, len(groups),
                        model_hash, vocabulary_validation=vocabulary_validation)
    if not domain_complete:
        return _unknown(case_id, contract, projection_id, projection_hash, vocabulary_hash,
                        "state domain declared incomplete", time.monotonic() - started,
                        feasible_count, len(groups), model_hash,
                        vocabulary_validation=vocabulary_validation)
    if feasible_count == 0:
        return _unknown(case_id, contract, projection_id, projection_hash, vocabulary_hash,
                        "finite domain contains no feasible states", time.monotonic() - started,
                        0, len(groups), model_hash,
                        vocabulary_validation=vocabulary_validation)
    return {
        "status": "adequate", "case_id": case_id,
        "instruction_id": contract.instruction_id, "instruction_text": contract.text,
        "operation": contract.operation, "model_id": MODEL_ID,
        "model_version": MODEL_VERSION, "model_hash": model_hash,
        "projection_id": projection_id, "projection_version": PROJECTION_VERSION,
        "projection_hash": projection_hash, "vocabulary_hash": vocabulary_hash,
        "state_domain_hash": state_domain_hash,
        "feasible_state_count": feasible_count, "observation_class_count": len(groups),
        "elapsed_seconds": round(time.monotonic() - started, 6),
        "scope": ("reviewed finite model with supplied vocabulary compatibility checked"
                  if vocabulary is not None else
                  "abstract finite model; independent of any supplied vocabulary"),
        "vocabulary_validation": vocabulary_validation or {"status": "not_supplied"},
        "reason": "all feasible states were exhaustively grouped",
        "search_complete": True, "domain_complete": True,
        "app_reachability_checked": False,
    }


def validate_serialized_witness(result, contract, states, *, projection_id,
                                model_id=MODEL_ID):
    """Recompute a witness and require membership in its frozen case domain."""
    try:
        if result.get("model_id") != model_id:
            return {"valid": False, "reason": "model identifier mismatch"}
        if result.get("model_version") != MODEL_VERSION:
            return {"valid": False, "reason": "model version mismatch"}
        if result.get("projection_id") != projection_id:
            return {"valid": False, "reason": "projection identifier mismatch"}
        if result.get("projection_version") != PROJECTION_VERSION:
            return {"valid": False, "reason": "projection version mismatch"}
        if result.get("projection_hash") != canonical_hash(PROJECTIONS[projection_id]):
            return {"valid": False, "reason": "projection hash mismatch"}
        serialized_domain = sorted((serialize_state(state) for state in states), key=_canonical)
        domain_hash = canonical_hash(serialized_domain)
        if result.get("state_domain_hash") != domain_hash:
            return {"valid": False, "reason": "declared state domain hash mismatch"}
        expected_model_hash = canonical_hash({
            "model_id": model_id, "contract": asdict(contract),
            "candidate_states": serialized_domain,
            "domain_complete": result.get("domain_complete"),
        })
        if result.get("instruction_id") != contract.instruction_id:
            return {"valid": False, "reason": "instruction identifier mismatch"}
        if result.get("model_hash") != expected_model_hash:
            return {"valid": False, "reason": "model hash mismatch"}
        domain_keys = {_canonical(state) for state in serialized_domain}
        witness = result["counterexample"]
        if (_canonical(witness["state_1"]) not in domain_keys
                or _canonical(witness["state_2"]) not in domain_keys):
            return {"valid": False, "reason": "witness state is outside the declared finite domain"}
        a = deserialize_state(witness["state_1"])
        b = deserialize_state(witness["state_2"])
        feasible_a, reason_a = feasible(a, contract)
        feasible_b, reason_b = feasible(b, contract)
        if not feasible_a or not feasible_b:
            return {"valid": False, "reason": f"infeasible witness state: {reason_a}; {reason_b}"}
        if contract.operation != result.get("operation"):
            return {"valid": False, "reason": "operation mismatch"}
        obs_a, err_a = accumulated_observation(a, contract, projection_id)
        obs_b, err_b = accumulated_observation(b, contract, projection_id)
        if err_a or err_b:
            return {"valid": False, "reason": f"projection error: {err_a}; {err_b}"}
        if _canonical(obs_a) != _canonical(obs_b):
            return {"valid": False, "reason": "observations differ"}
        label_a, label_b = authorized(a, contract), authorized(b, contract)
        if label_a == label_b:
            return {"valid": False, "reason": "authorization labels do not differ"}
        if (_canonical(witness["observation_1"]) != _canonical(obs_a)
                or _canonical(witness["observation_2"]) != _canonical(obs_b)):
            return {"valid": False, "reason": "serialized observations do not match recomputation"}
        if (witness["authorization_1"] != label_a
                or witness["authorization_2"] != label_b):
            return {"valid": False, "reason": "serialized labels do not match recomputation"}
        return {"valid": True, "reason": "feasible states, retained observations, and decisions independently recomputed"}
    except Exception as exc:
        return {"valid": False, "reason": f"invalid serialized witness: {type(exc).__name__}: {exc}"}


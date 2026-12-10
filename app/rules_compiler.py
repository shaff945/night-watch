import hashlib
import json
import logging
from typing import Any

from app.llm import call_llm
from app.registry import DECISIONS, OPERATORS, REASON_CODES, keyword_table_text

logger = logging.getLogger("night_watch.compiler")

# Cache across sessions: sha256(rule_text) -> compiled rule body (when, then, stop)
_RULE_CACHE: dict[str, dict[str, Any]] = {}


class CompilationError(Exception):
    pass


def _build_system_prompt() -> str:
    return f"""You are a strict compiler that translates English bank fraud rules into an exact JSON rule language.
Output ONLY a JSON array of objects — no markdown, no code fences, no prose.

TARGET FORMAT (one object per input rule):
{{
  "id": "<exact input rule id>",
  "when": <condition>,
  "then": {{ "decision": "APPROVE"|"HOLD"|"DECLINE", "reason": "<REASON_CODE>", "freeze": true|false }},
  "stop": true|false
}}

CONDITION FORMS (max nesting 5):
- Leaf: {{ "fact": "<keyword>", "op": "<op>", "value": <val> }}
- All:  {{ "all": [ <condition>, ... ] }}
- Any:  {{ "any": [ <condition>, ... ] }}
- Not:  {{ "not": <condition> }}

OPERATORS: eq, neq, gt, gte, lt, lte, in, not_in, contains_any, is_missing.
(For is_missing, set "value": null.)

CONVENTIONS:
- gte = "X or more" / "at least X"; lte = "X or less" / "no more than X"; gt = "more than X"; lt = "less than X".
- neq = "is not equal to" / "is something other than"; not = "it is not the case that ..." (wraps the whole group); is_missing = "is missing or null".
- in = "is one of"; not_in = "is none of" (also for 1-element lists); contains_any = "contains any of these, ignoring case".
- "Both ... and ..." / "all of these" -> all; "either ... or ..." / "any one of these" -> any. Empty all=[] is true; empty any=[] is false.
- Numbers are plain integers (ignore units like "Taka" or "minutes"). Double-quoted text is exact string. "the number 1" -> 1; "the string \\"7000\\"" -> "7000". Booleans: true/false.
- Enum mappings: "elderly customers"->"ELDERLY", "aged 60 or more"->"60+", "sent by RTGS"->"RTGS", "NPSB"->"NPSB", "BEFTN"->"BEFTN", "INTERNAL"->"INTERNAL", "ONLINE"->"ONLINE", "POS"->"POS".
- Decisions: approve->APPROVE, hold->HOLD, decline->DECLINE.
- Reasons: "account takeover"->ACCOUNT_TAKEOVER, "mule activity"->MULE_ACTIVITY, "social engineering scam"->SOCIAL_ENGINEERING_SCAM, "card testing"->CARD_TESTING, "dormant reactivation"->DORMANT_REACTIVATION, "no fraud reason"->NONE.
- Freeze: "and freeze the account" -> "freeze": true (only on DECLINE), otherwise "freeze": false.
- Stop: "don't check any further rules" -> "stop": true; "keep checking the rest" -> "stop": false.
- "outgoing payments (transfers, MFS cash-outs, card payments or bill payments)" -> f.out_count_* / f.out_sum_* / f.out_cnt_60m / f.mins_since_out.
- "never paid before" -> {{ "fact": "counterparty.is_new", "op": "eq", "value": true }}.
- Pick the EXACT keyword from the table below matching window length, key, and whether the current event counts.
- If the text mentions a metric or window NOT in the table (e.g. risk score or unlisted window), use a made-up name like "unknown.metric_name". Never invent a different window.
- Never add extra conditions and never drop any spoken condition.

{keyword_table_text()}

WORKED EXAMPLES:
Example 1 input:
[{{"id": "R-ATO-02", "text": "If the customer's SIM was swapped 60 minutes ago or less, and it's a transfer to a payee they have never paid before, and on top of both of those either the amount is 50000 Taka or more or the account has already sent 1 or more outgoing payments (transfers, MFS cash-outs, card payments or bill payments) in the 10 minutes before this one, then decline it as an account takeover, freeze the account, and don't check any further rules."}}]
Example 1 output:
[{{"id": "R-ATO-02", "when": {{"all": [{{"fact": "f.mins_since_sim_swap", "op": "lte", "value": 60}}, {{"fact": "counterparty.is_new", "op": "eq", "value": true}}, {{"any": [{{"fact": "event.amount", "op": "gte", "value": 50000}}, {{"fact": "f.out_count_10m", "op": "gte", "value": 1}}]}}]}}, "then": {{"decision": "DECLINE", "reason": "ACCOUNT_TAKEOVER", "freeze": true}}, "stop": true}}]

Example 2 input:
[{{"id": "R-ATO-03", "text": "If the customer has failed to log in 2 or more times in the 45 minutes before this event, and their SIM was swapped 60 minutes ago or less, hold it for the analysts as an account takeover, and keep checking the rest."}}]
Example 2 output:
[{{"id": "R-ATO-03", "when": {{"all": [{{"fact": "f.failed_logins_45m", "op": "gte", "value": 2}}, {{"fact": "f.mins_since_sim_swap", "op": "lte", "value": 60}}]}}, "then": {{"decision": "HOLD", "reason": "ACCOUNT_TAKEOVER", "freeze": false}}, "stop": false}}]
"""


def _validate_condition(cond: Any, depth: int = 1) -> str | None:
    if depth > 6:
        return "Condition nesting exceeds maximum depth"
    if not isinstance(cond, dict):
        return "Condition must be a JSON object"

    if "all" in cond:
        if not isinstance(cond["all"], list):
            return "'all' must be a list"
        for child in cond["all"]:
            err = _validate_condition(child, depth + 1)
            if err:
                return err
        return None

    if "any" in cond:
        if not isinstance(cond["any"], list):
            return "'any' must be a list"
        for child in cond["any"]:
            err = _validate_condition(child, depth + 1)
            if err:
                return err
        return None

    if "not" in cond:
        return _validate_condition(cond["not"], depth + 1)

    # Leaf condition
    fact = cond.get("fact")
    op = cond.get("op")
    if not isinstance(fact, str) or not fact:
        return "Leaf 'fact' must be a non-empty string"
    if op not in OPERATORS:
        return f"Invalid operator: {op!r}"

    val = cond.get("value")
    if op in ("gt", "gte", "lt", "lte"):
        if type(val) is not int:
            return f"Operator '{op}' requires integer value, got {val!r}"
    elif op in ("in", "not_in"):
        if not isinstance(val, list):
            return f"Operator '{op}' requires list value"
    elif op == "contains_any":
        if not isinstance(val, list) or not all(isinstance(x, str) for x in val):
            return "Operator 'contains_any' requires list of strings"

    return None


def _validate_compiled_batch(raw_text: str, expected_ids: list[str]) -> tuple[list[dict[str, Any]] | None, str | None]:
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        cleaned = "\n".join(lines[1:-1] if lines[-1].strip() == "```" else lines[1:])

    try:
        parsed = json.loads(cleaned)
    except Exception as exc:
        return None, f"Invalid JSON: {exc}"

    if not isinstance(parsed, list):
        return None, "Top-level output must be a JSON array"

    by_id: dict[str, dict[str, Any]] = {}
    for item in parsed:
        if not isinstance(item, dict):
            return None, "Each rule must be a JSON object"
        rid = item.get("id")
        if not isinstance(rid, str):
            return None, "Rule missing string 'id'"
        if "when" not in item or "then" not in item or "stop" not in item:
            return None, f"Rule {rid} missing when/then/stop"

        err = _validate_condition(item["when"])
        if err:
            return None, f"Rule {rid}: {err}"

        then = item["then"]
        if not isinstance(then, dict):
            return None, f"Rule {rid}: 'then' must be an object"
        dec = then.get("decision")
        reason = then.get("reason")
        freeze = then.get("freeze", False)

        if dec not in DECISIONS:
            return None, f"Rule {rid}: invalid decision {dec!r}"
        if reason not in REASON_CODES:
            return None, f"Rule {rid}: invalid reason {reason!r}"
        if type(freeze) is not bool:
            return None, f"Rule {rid}: freeze must be boolean"
        if freeze and dec != "DECLINE":
            return None, f"Rule {rid}: freeze=true is only allowed on DECLINE"
        if type(item["stop"]) is not bool:
            return None, f"Rule {rid}: stop must be boolean"

        by_id[rid] = {
            "id": rid,
            "when": item["when"],
            "then": {"decision": dec, "reason": reason, "freeze": freeze},
            "stop": item["stop"],
        }

    missing = [rid for rid in expected_ids if rid not in by_id]
    if missing:
        return None, f"Missing rule ids in output: {missing}"

    return [by_id[rid] for rid in expected_ids], None


def _text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


async def compile_ruleset(ruleset: dict[str, Any]) -> list[dict[str, Any]]:
    """Compile all rules in a ruleset into validated JSON rules, using sha256 cache."""
    input_rules = ruleset.get("rules", [])
    if not input_rules:
        return []

    to_compile: list[dict[str, str]] = []
    for r in input_rules:
        h = _text_hash(r["text"])
        if h not in _RULE_CACHE:
            to_compile.append({"id": r["id"], "text": r["text"]})

    if to_compile:
        system_prompt = _build_system_prompt()
        user_prompt = json.dumps(to_compile, ensure_ascii=False)
        expected_ids = [r["id"] for r in to_compile]

        last_err = "Unknown compilation error"
        compiled_batch: list[dict[str, Any]] | None = None

        for attempt in range(2):
            prompt = user_prompt if attempt == 0 else (
                f"{user_prompt}\n\nYour previous output failed validation with error: {last_err}. "
                "Fix it and output ONLY the valid JSON array."
            )
            try:
                raw_out = await call_llm(system_prompt, prompt)
            except Exception as exc:
                last_err = f"LLM API call failed: {exc}"
                logger.warning("Compile attempt %d failed: %s", attempt + 1, last_err)
                continue

            compiled_batch, err = _validate_compiled_batch(raw_out, expected_ids)
            if compiled_batch is not None:
                break
            last_err = err or "Validation failed"
            logger.warning("Compile attempt %d invalid: %s", attempt + 1, last_err)

        if compiled_batch is None:
            raise CompilationError(last_err)

        text_by_id = {r["id"]: r["text"] for r in to_compile}
        for comp in compiled_batch:
            h = _text_hash(text_by_id[comp["id"]])
            _RULE_CACHE[h] = {
                "when": comp["when"],
                "then": comp["then"],
                "stop": comp["stop"],
            }

    # Assemble final compiled rules with metadata from JSON, sorted by (priority, id)
    final_rules: list[dict[str, Any]] = []
    for r in input_rules:
        cached = _RULE_CACHE[_text_hash(r["text"])]
        final_rules.append({
            "id": r["id"],
            "priority": r["priority"],
            "enabled": r["enabled"],
            "when": cached["when"],
            "then": cached["then"],
            "stop": cached["stop"],
        })

    final_rules.sort(key=lambda x: (x["priority"], x["id"]))
    logger.info("Compiled ruleset %s: %s", ruleset.get("version"), json.dumps(final_rules))
    return final_rules
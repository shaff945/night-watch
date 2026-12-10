import unicodedata
from typing import Any

from app.facts import get_fact
from app.session import Session

SEVERITY = {"APPROVE": 1, "HOLD": 2, "DECLINE": 3}


def _collect_facts(cond: dict[str, Any], out: set[str]) -> None:
    if "all" in cond:
        for child in cond["all"]:
            _collect_facts(child, out)
    elif "any" in cond:
        for child in cond["any"]:
            _collect_facts(child, out)
    elif "not" in cond:
        _collect_facts(cond["not"], out)
    else:
        fact = cond.get("fact")
        if isinstance(fact, str) and not fact.startswith("event."):
            out.add(fact)


def _eval_leaf(fact_val: Any, op: str, val: Any) -> bool:
    if op == "is_missing":
        return fact_val is None

    if fact_val is None:
        return False

    if op == "eq":
        return type(fact_val) is type(val) and fact_val == val

    if op == "neq":
        return type(fact_val) is type(val) and fact_val != val

    if op in ("gt", "gte", "lt", "lte"):
        if type(fact_val) is not int or type(val) is not int:
            return False
        if op == "gt":
            return fact_val > val
        if op == "gte":
            return fact_val >= val
        if op == "lt":
            return fact_val < val
        return fact_val <= val

    if op == "in":
        if not isinstance(val, list):
            return False
        return any(type(fact_val) is type(el) and fact_val == el for el in val)

    if op == "not_in":
        if not isinstance(val, list):
            return False
        return not any(type(fact_val) is type(el) and fact_val == el for el in val)

    if op == "contains_any":
        if not isinstance(fact_val, str) or not isinstance(val, list):
            return False
        norm_fact = unicodedata.normalize("NFC", fact_val).lower()
        for el in val:
            if isinstance(el, str):
                norm_el = unicodedata.normalize("NFC", el).lower()
                if norm_el in norm_fact:
                    return True
        return False

    return False


def _eval_cond(cond: dict[str, Any], event: dict[str, Any], session: Session, facts_cache: dict[str, Any]) -> bool:
    if "all" in cond:
        return all(_eval_cond(c, event, session, facts_cache) for c in cond["all"])
    if "any" in cond:
        return any(_eval_cond(c, event, session, facts_cache) for c in cond["any"])
    if "not" in cond:
        return not _eval_cond(cond["not"], event, session, facts_cache)

    fact_name = cond["fact"]
    if fact_name in facts_cache:
        fact_val = facts_cache[fact_name]
    else:
        fact_val = get_fact(fact_name, event, session)
        facts_cache[fact_name] = fact_val

    return _eval_leaf(fact_val, cond["op"], cond.get("value"))


def combine_matches(matched: list[dict[str, Any]], default: dict[str, str]) -> tuple[str, list[str], bool]:
    """Assumption A8: most severe decision wins (DECLINE > HOLD > APPROVE)."""
    if not matched:
        return default.get("decision", "APPROVE"), [default.get("reason", "NONE")], False

    best_decision = max((r["then"]["decision"] for r in matched), key=lambda d: SEVERITY.get(d, 0))

    reasons: list[str] = []
    for r in matched:
        code = r["then"]["reason"]
        if code not in reasons:
            reasons.append(code)

    should_freeze = (
        best_decision == "DECLINE"
        and any(r["then"]["decision"] == "DECLINE" and r["then"].get("freeze", False) for r in matched)
    )
    return best_decision, reasons, should_freeze


def evaluate(
    rules_sorted: list[dict[str, Any]] | None,
    default: dict[str, str],
    event: dict[str, Any],
    session: Session,
) -> dict[str, Any]:
    """Evaluate enabled compiled rules in (priority, id) order."""
    if not rules_sorted:
        return {
            "decision": default.get("decision", "APPROVE"),
            "reason_codes": [default.get("reason", "NONE")],
            "matched_rules": [],
            "freeze": False,
            "facts": {},
        }

    enabled_rules = [r for r in rules_sorted if r.get("enabled", True)]

    # Compute all non-event.* facts read by enabled rules ONCE
    facts_needed: set[str] = set()
    for r in enabled_rules:
        _collect_facts(r["when"], facts_needed)

    response_facts: dict[str, Any] = {
        name: get_fact(name, event, session) for name in facts_needed
    }
    facts_cache: dict[str, Any] = dict(response_facts)

    matched: list[dict[str, Any]] = []
    for r in enabled_rules:
        if _eval_cond(r["when"], event, session, facts_cache):
            matched.append(r)
            if r.get("stop", False):
                break

    decision, reason_codes, should_freeze = combine_matches(matched, default)
    return {
        "decision": decision,
        "reason_codes": reason_codes,
        "matched_rules": [r["id"] for r in matched],
        "freeze": should_freeze,
        "facts": response_facts,
    }
import logging
from typing import Any

from app.session import Session
from app.ledger import (
    apply_analyst_verdict,
    apply_money_in,
    apply_money_out,
    can_hold,
    freeze_account,
)
from app.rule_engine import evaluate
from app.rules_compiler import CompilationError, compile_ruleset

logger = logging.getLogger("night_watch.pipeline")

MONEY_IN_TYPES = {"SALARY_CREDIT", "REMITTANCE_IN"}
MONEY_OUT_TYPES = {"TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY"}

ACK_RESPONSE = {
    "decision": "ACK",
    "reason_codes": ["NONE"],
    "matched_rules": [],
    "actions": [],
}


async def process_event(session: Session, event: dict[str, Any]) -> tuple[dict[str, Any], int]:
    """Full money pipeline steps 1-7 (Problem Statement §10.2)."""
    event_type = event["type"]

    # Non-money events
    if event_type not in MONEY_IN_TYPES and event_type not in MONEY_OUT_TYPES:
        if event_type == "SESSION_START":
            rules_obj = event["config"].get("rules") or {}
            session.rules_raw = rules_obj
            session.ruleset_default = rules_obj.get(
                "default", {"decision": "APPROVE", "reason": "NONE"}
            )
            try:
                session.rules_compiled = await compile_ruleset(rules_obj)
            except CompilationError as exc:
                logger.error("SESSION_START compilation failed: %s", exc)
                session.rules_compiled = None
                return {"error": "COMPILATION_FAILED"}, 422

        elif event_type == "RULES_UPDATE":
            rules_obj = event.get("rules") or {}
            try:
                compiled = await compile_ruleset(rules_obj)
                session.rules_raw = rules_obj
                session.rules_compiled = compiled
                session.ruleset_default = rules_obj.get(
                    "default", {"decision": "APPROVE", "reason": "NONE"}
                )
            except CompilationError as exc:
                logger.error("RULES_UPDATE compilation failed (keeping old rules): %s", exc)
                return {"error": "COMPILATION_FAILED"}, 422

        elif event_type == "ANALYST_VERDICT":
            apply_analyst_verdict(session, event)

        return dict(ACK_RESPONSE), 200

    account_id = event["account_id"]
    amount = event["amount"]
    acc = session.accounts[account_id]

    # Step 1: Money coming in (always credited, even if frozen)
    if event_type in MONEY_IN_TYPES:
        balance_after = apply_money_in(session, event)
        return {
            "decision": "APPROVE",
            "reason_codes": ["NONE"],
            "matched_rules": [],
            "actions": [],
            "balance_after": balance_after,
            "facts": {},
            "explanation": f"Credited {amount} Taka via {event_type}.",
        }, 200

    # Step 2: Frozen account (money-out)
    if acc["frozen"]:
        return {
            "decision": "DECLINE",
            "reason_codes": ["ACCOUNT_FROZEN"],
            "matched_rules": [],
            "actions": [],
            "balance_after": acc["balance"],
            "facts": {},
            "explanation": "Declined because the source account is frozen.",
        }, 200

    # Step 3: Insufficient funds
    if acc["balance"] < amount:
        return {
            "decision": "DECLINE",
            "reason_codes": ["INSUFFICIENT_FUNDS"],
            "matched_rules": [],
            "actions": [],
            "balance_after": acc["balance"],
            "facts": {},
            "explanation": "Declined due to insufficient available balance.",
        }, 200

    # Step 4: Rule engine
    res = evaluate(session.rules_compiled, session.ruleset_default, event, session)
    decision = res["decision"]
    reason_codes = res["reason_codes"]
    matched_rules = res["matched_rules"]
    should_freeze = res["freeze"]
    facts = res["facts"]

    # Step 5: Hold capacity
    if decision == "HOLD" and not can_hold(session, event["ts"]):
        decision = "APPROVE"
        reason_codes = ["HOLD_CAPACITY_EXCEEDED"]

    # Step 6: Freeze
    actions: list[dict[str, str]] = []
    if decision == "DECLINE" and should_freeze:
        actions = [{"type": "FREEZE", "account_id": account_id}]
        freeze_account(session, account_id)

    # Step 7: Apply money & build response
    balance_after = apply_money_out(session, event, decision)

    if matched_rules:
        explanation = f"{decision} by {', '.join(matched_rules)} ({', '.join(reason_codes)})."
    else:
        explanation = f"{decision} ({', '.join(reason_codes)})."

    return {
        "decision": decision,
        "reason_codes": reason_codes,
        "matched_rules": matched_rules,
        "actions": actions,
        "balance_after": balance_after,
        "facts": facts,
        "explanation": explanation,
    }, 200
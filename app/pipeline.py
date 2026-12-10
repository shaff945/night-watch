from typing import Any
from app.session import Session

MONEY_IN_TYPES = {"SALARY_CREDIT", "REMITTANCE_IN"}
MONEY_OUT_TYPES = {"TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY"}

ACK_RESPONSE = {
    "decision": "ACK",
    "reason_codes": ["NONE"],
    "matched_rules": [],
    "actions": [],
}


def process_event(session: Session, event: dict[str, Any]) -> tuple[dict[str, Any], int]:
    """Phase 1 pipeline: money-in, frozen check, funds check, default APPROVE & debit."""
    event_type = event.get("type")

    # Non-money events
    if event_type not in MONEY_IN_TYPES and event_type not in MONEY_OUT_TYPES:
        if event_type == "RULES_UPDATE":
            rules_obj = event.get("rules") or {}
            session.rules_raw = rules_obj
            session.ruleset_default = rules_obj.get(
                "default", {"decision": "APPROVE", "reason": "NONE"}
            )
        return dict(ACK_RESPONSE), 200

    account_id = event.get("account_id")
    amount = event.get("amount")

    if account_id not in session.accounts:
        return {"error": "UNKNOWN_ACCOUNT"}, 400

    acc = session.accounts[account_id]

    # Step 1: Money coming in (always credited, even if frozen)
    if event_type in MONEY_IN_TYPES:
        acc["balance"] += amount
        return {
            "decision": "APPROVE",
            "reason_codes": ["NONE"],
            "matched_rules": [],
            "actions": [],
            "balance_after": acc["balance"],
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

    # Step 4-7 (Phase 1 placeholder): APPROVE and debit
    acc["balance"] -= amount
    if event_type == "TRANSFER" and event.get("rail") == "INTERNAL":
        cp_acc_id = (event.get("counterparty") or {}).get("account_id")
        if cp_acc_id in session.accounts:
            session.accounts[cp_acc_id]["balance"] += amount

    return {
        "decision": "APPROVE",
        "reason_codes": ["NONE"],
        "matched_rules": [],
        "actions": [],
        "balance_after": acc["balance"],
        "facts": {},
        "explanation": "Approved (default decision).",
    }, 200
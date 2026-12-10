from typing import Any
from app.session import Session


def dhaka_hour_key(ts: str) -> str:
    """Return 'YYYY-MM-DDTHH' from a Dhaka timestamp 'YYYY-MM-DDTHH:MM:SS+06:00'."""
    return ts[:13]


def can_hold(session: Session, ts: str) -> bool:
    """Check if this Dhaka hour still has analyst hold capacity."""
    hour_key = dhaka_hour_key(ts)
    used = session.hold_used.get(hour_key, 0)
    limit = session.config.get("hold_capacity_per_hour", 0)
    return used < limit


def freeze_account(session: Session, account_id: str) -> None:
    """Permanently freeze an account for the rest of the night."""
    session.accounts[account_id]["frozen"] = True


def apply_money_in(session: Session, event: dict[str, Any]) -> int:
    """Credit money-in (SALARY_CREDIT, REMITTANCE_IN), even into a frozen account."""
    account_id = event["account_id"]
    amount = event["amount"]
    session.accounts[account_id]["balance"] += amount
    return session.accounts[account_id]["balance"]


def apply_money_out(session: Session, event: dict[str, Any], decision: str) -> int:
    """Apply APPROVE, HOLD, or DECLINE money effects and return balance_after."""
    account_id = event["account_id"]
    amount = event["amount"]
    seq = event["seq"]
    is_internal = event["type"] == "TRANSFER" and event.get("rail") == "INTERNAL"
    cp_acc_id = event["counterparty"]["account_id"] if is_internal else None

    if decision == "APPROVE":
        session.accounts[account_id]["balance"] -= amount
        if is_internal and cp_acc_id in session.accounts:
            session.accounts[cp_acc_id]["balance"] += amount

    elif decision == "HOLD":
        # Reserve funds (reduces available balance) and consume hourly capacity
        session.accounts[account_id]["balance"] -= amount
        hour_key = dhaka_hour_key(event["ts"])
        session.hold_used[hour_key] = session.hold_used.get(hour_key, 0) + 1
        session.holds[seq] = {
            "account_id": account_id,
            "amount": amount,
            "internal_to": cp_acc_id,
            "open": True,
        }

    elif decision == "DECLINE":
        pass

    return session.accounts[account_id]["balance"]


def apply_analyst_verdict(session: Session, event: dict[str, Any]) -> None:
    """Handle ANALYST_VERDICT: resolve open holds and record confirmed fraud payees."""
    ref_seq = event["ref_seq"]
    verdict = event["verdict"]

    # 1. FRAUD verdict on a TRANSFER always marks its payee as confirmed fraud
    if verdict == "FRAUD" and ref_seq in session.stored:
        ref_payload, _, ref_status = session.stored[ref_seq]
        if ref_status == 200 and ref_payload.get("type") == "TRANSFER":
            cp_id = (ref_payload.get("counterparty") or {}).get("account_id")
            if cp_id:
                session.fraud_payees.add(cp_id)

    # 2. Money effect only if ref_seq was an open HOLD
    hold = session.holds.get(ref_seq)
    if hold is None or not hold["open"]:
        return

    hold["open"] = False
    if verdict == "FRAUD":
        # Release reserved funds back to sender
        session.accounts[hold["account_id"]]["balance"] += hold["amount"]
    elif verdict == "LEGIT":
        # Capture reservation; credit receiver if it was an INTERNAL transfer
        if hold["internal_to"] and hold["internal_to"] in session.accounts:
            session.accounts[hold["internal_to"]]["balance"] += hold["amount"]
from datetime import date
from typing import Any

from app.features import compute_feature
from app.history import get_nested, parse_ts_epoch
from app.registry import BUILTIN_FACTS, FEATURES, OUTGOING_TYPES
from app.session import Session


def compute_builtin(name: str, event: dict[str, Any], session: Session) -> Any:
    """Compute a built-in fact for the current event and session state."""
    etype = event.get("type")
    is_money_out = etype in OUTGOING_TYPES

    if name == "account.balance":
        if not is_money_out:
            return None
        acc = session.accounts.get(event.get("account_id", ""))
        return acc["balance"] if acc else None

    if name == "txn.hour":
        if not is_money_out:
            return None
        return int(event["ts"][11:13])

    if name == "txn.geo_is_home":
        if not is_money_out:
            return None
        geo = event.get("geo")
        home_geo = get_nested(event, "customer.home_geo")
        if geo is None or home_geo is None:
            return None
        return geo == home_geo

    if name == "txn.amount_pct_of_monthly_avg":
        if not is_money_out:
            return None
        amount = event.get("amount")
        avg = get_nested(event, "customer.avg_monthly_out")
        if type(amount) is not int or type(avg) is not int:
            return None
        return (amount * 100) // max(1, avg)

    # Counterparty built-ins: TRANSFER only
    if etype != "TRANSFER":
        return None

    cp = event.get("counterparty") or {}
    if name == "counterparty.is_new":
        return cp.get("first_seen") is None

    if name == "counterparty.first_seen_days":
        first_seen = cp.get("first_seen")
        if not isinstance(first_seen, str):
            return None
        ev_date = date.fromisoformat(event["ts"][:10])
        fs_date = date.fromisoformat(first_seen)
        return (ev_date - fs_date).days

    if name == "counterparty.confirmed_fraud":
        cp_id = cp.get("account_id")
        return cp_id in session.fraud_payees if cp_id else False

    if name == "counterparty.mins_since_beneficiary_add":
        cust_id = get_nested(event, "customer.id")
        cp_id = cp.get("account_id")
        if not cust_id or not cp_id:
            return None
        t_now = parse_ts_epoch(event["ts"])
        latest_ts: int | None = None
        for past in session.history:
            if past.get("type") != "BENEFICIARY_ADD":
                continue
            if get_nested(past, "customer.id") == cust_id and get_nested(past, "beneficiary.account_id") == cp_id:
                latest_ts = parse_ts_epoch(past["ts"])
        if latest_ts is None:
            return None
        return (t_now - latest_ts) // 60

    return None


def get_fact(name: str, event: dict[str, Any], session: Session) -> Any:
    """Resolve any fact: event.<path>, f.*, built-ins, or None for unknown."""
    if name.startswith("event."):
        return get_nested(event, name[6:])
    if name in FEATURES:
        return compute_feature(name, event, session.history)
    if name in BUILTIN_FACTS:
        return compute_builtin(name, event, session)
    return None
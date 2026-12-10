import re
from datetime import datetime
from typing import Any

EVENT_TYPES = {
    "ANALYST_VERDICT",
    "BENEFICIARY_ADD",
    "BILL_PAY",
    "CARD_TXN",
    "DEVICE_CHANGE",
    "LOGIN",
    "MFS_CASHOUT",
    "PASSWORD_RESET",
    "REMITTANCE_IN",
    "RULES_UPDATE",
    "SALARY_CREDIT",
    "SESSION_END",
    "SESSION_START",
    "SIM_SWAP",
    "TRANSFER",
}

MONEY_TYPES = {
    "TRANSFER",
    "MFS_CASHOUT",
    "CARD_TXN",
    "BILL_PAY",
    "SALARY_CREDIT",
    "REMITTANCE_IN",
}

REQUIRED_FIELDS_BY_TYPE: dict[str, list[str]] = {
    "ANALYST_VERDICT": ["ref_seq", "verdict"],
    "BENEFICIARY_ADD": ["customer", "beneficiary"],
    "BILL_PAY": ["customer", "account_id", "amount", "biller_category"],
    "CARD_TXN": ["customer", "account_id", "amount", "card_id", "merchant", "entry_mode"],
    "DEVICE_CHANGE": ["customer", "old_device_id", "new_device_id"],
    "LOGIN": ["customer", "device_id", "geo", "success"],
    "MFS_CASHOUT": ["customer", "account_id", "amount", "agent_id", "geo"],
    "PASSWORD_RESET": ["customer", "device_id", "method"],
    "REMITTANCE_IN": ["customer", "account_id", "amount", "source_country"],
    "RULES_UPDATE": ["rules"],
    "SALARY_CREDIT": ["customer", "account_id", "amount", "source"],
    "SESSION_END": [],
    "SESSION_START": ["config"],
    "SIM_SWAP": ["customer"],
    "TRANSFER": ["customer", "account_id", "amount", "rail", "device_id", "geo", "counterparty"],
}

VALID_RAILS = {"NPSB", "BEFTN", "RTGS", "INTERNAL"}
VALID_ENTRY_MODES = {"ONLINE", "POS"}
VALID_VERDICTS = {"FRAUD", "LEGIT"}
VALID_SEGMENTS = {"STUDENT", "SALARIED", "BUSINESS", "ELDERLY", "EXPAT_FAMILY", "GENERAL"}
VALID_AGE_BANDS = {"18-25", "26-35", "36-45", "46-59", "60+"}

TS_REGEX = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+06:00$")
DATE_REGEX = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def is_strict_int(val: Any) -> bool:
    return type(val) is int


def is_valid_ts(val: Any) -> bool:
    if not isinstance(val, str) or not TS_REGEX.match(val):
        return False
    try:
        datetime.fromisoformat(val)
        return True
    except ValueError:
        return False


def is_valid_date(val: Any) -> bool:
    if not isinstance(val, str) or not DATE_REGEX.match(val):
        return False
    try:
        datetime.strptime(val, "%Y-%m-%d")
        return True
    except ValueError:
        return False


def _validate_customer(cust: Any) -> tuple[int, str] | None:
    if not isinstance(cust, dict):
        return 400, "INVALID_FIELD"
    req = [
        "id",
        "segment",
        "age_band",
        "account_age_days",
        "last_active_days",
        "avg_monthly_out",
        "home_geo",
    ]
    for k in req:
        if k not in cust or cust[k] is None:
            return 400, "MISSING_FIELD"

    if not isinstance(cust["id"], str) or not isinstance(cust["home_geo"], str):
        return 400, "INVALID_FIELD"
    if cust["segment"] not in VALID_SEGMENTS:
        return 400, "INVALID_FIELD"
    if cust["age_band"] not in VALID_AGE_BANDS:
        return 400, "INVALID_FIELD"
    if not is_strict_int(cust["account_age_days"]) or cust["account_age_days"] < 0:
        return 400, "INVALID_FIELD"
    if not is_strict_int(cust["last_active_days"]) or cust["last_active_days"] < 0:
        return 400, "INVALID_FIELD"
    if not is_strict_int(cust["avg_monthly_out"]) or cust["avg_monthly_out"] < 0:
        return 400, "INVALID_FIELD"
    return None


def _validate_counterparty(cp: Any) -> tuple[int, str] | None:
    if not isinstance(cp, dict):
        return 400, "INVALID_FIELD"
    for k in ("account_id", "bank", "name"):
        if k not in cp or cp[k] is None:
            return 400, "MISSING_FIELD"
        if not isinstance(cp[k], str):
            return 400, "INVALID_FIELD"
    # first_seen key is required, value may be null or YYYY-MM-DD
    if "first_seen" not in cp:
        return 400, "MISSING_FIELD"
    if cp["first_seen"] is not None and not is_valid_date(cp["first_seen"]):
        return 400, "INVALID_FIELD"
    return None


def _validate_beneficiary(ben: Any) -> tuple[int, str] | None:
    if not isinstance(ben, dict):
        return 400, "INVALID_FIELD"
    for k in ("account_id", "bank", "name"):
        if k not in ben or ben[k] is None:
            return 400, "MISSING_FIELD"
        if not isinstance(ben[k], str):
            return 400, "INVALID_FIELD"
    return None


def _validate_merchant(merch: Any) -> tuple[int, str] | None:
    if not isinstance(merch, dict):
        return 400, "INVALID_FIELD"
    for k in ("id", "category", "country"):
        if k not in merch or merch[k] is None:
            return 400, "MISSING_FIELD"
        if not isinstance(merch[k], str):
            return 400, "INVALID_FIELD"
    return None


def _validate_config(cfg: Any) -> tuple[int, str] | None:
    if not isinstance(cfg, dict):
        return 400, "INVALID_FIELD"
    req = [
        "night_start",
        "night_end",
        "hold_capacity_per_hour",
        "gap_timeout_ms",
        "accounts",
        "rules",
    ]
    for k in req:
        if k not in cfg or cfg[k] is None:
            return 400, "MISSING_FIELD"
    if not is_valid_ts(cfg["night_start"]) or not is_valid_ts(cfg["night_end"]):
        return 400, "INVALID_FIELD"
    if not is_strict_int(cfg["hold_capacity_per_hour"]) or cfg["hold_capacity_per_hour"] < 0:
        return 400, "INVALID_FIELD"
    if not is_strict_int(cfg["gap_timeout_ms"]) or cfg["gap_timeout_ms"] <= 0:
        return 400, "INVALID_FIELD"
    if not isinstance(cfg["accounts"], list) or not isinstance(cfg["rules"], dict):
        return 400, "INVALID_FIELD"
    return None


def validate_event(event: Any, sessions: dict[str, Any]) -> tuple[int, str] | None:
    """Validate one event. Returns (http_status, error_code) or None if valid."""
    if not isinstance(event, dict):
        return 400, "MALFORMED_JSON"

    # 1. Check type first (if present and non-null, must be a known event type)
    if "type" not in event or event["type"] is None:
        return 400, "MISSING_FIELD"
    event_type = event["type"]
    if not isinstance(event_type, str) or event_type not in EVENT_TYPES:
        return 400, "UNKNOWN_TYPE"

    # 2. Required envelope fields
    for field in ("session_id", "seq", "ts", "received_at"):
        if field not in event or event[field] is None:
            return 400, "MISSING_FIELD"

    # 3. Required type-specific fields
    for field in REQUIRED_FIELDS_BY_TYPE[event_type]:
        if field not in event or event[field] is None:
            return 400, "MISSING_FIELD"

    # 4. Field types & values (INVALID_FIELD)
    if not isinstance(event["session_id"], str) or not event["session_id"]:
        return 400, "INVALID_FIELD"
    if not is_strict_int(event["seq"]) or event["seq"] < 1:
        return 400, "INVALID_FIELD"
    if not is_valid_ts(event["ts"]) or not is_valid_ts(event["received_at"]):
        return 400, "INVALID_FIELD"

    if "customer" in REQUIRED_FIELDS_BY_TYPE[event_type]:
        err = _validate_customer(event["customer"])
        if err:
            return err

    if event_type in MONEY_TYPES:
        if not isinstance(event["account_id"], str):
            return 400, "INVALID_FIELD"
        if not is_strict_int(event["amount"]) or event["amount"] <= 0:
            return 400, "INVALID_FIELD"

    if event_type == "TRANSFER":
        if event["rail"] not in VALID_RAILS:
            return 400, "INVALID_FIELD"
        if not isinstance(event["device_id"], str) or not isinstance(event["geo"], str):
            return 400, "INVALID_FIELD"
        err = _validate_counterparty(event["counterparty"])
        if err:
            return err
        if "memo" in event and event["memo"] is not None and not isinstance(event["memo"], str):
            return 400, "INVALID_FIELD"

    elif event_type == "MFS_CASHOUT":
        if not isinstance(event["agent_id"], str) or not isinstance(event["geo"], str):
            return 400, "INVALID_FIELD"
        if "memo" in event and event["memo"] is not None and not isinstance(event["memo"], str):
            return 400, "INVALID_FIELD"

    elif event_type == "CARD_TXN":
        if not isinstance(event["card_id"], str):
            return 400, "INVALID_FIELD"
        if event["entry_mode"] not in VALID_ENTRY_MODES:
            return 400, "INVALID_FIELD"
        err = _validate_merchant(event["merchant"])
        if err:
            return err

    elif event_type == "BILL_PAY":
        if not isinstance(event["biller_category"], str):
            return 400, "INVALID_FIELD"

    elif event_type == "SALARY_CREDIT":
        if not isinstance(event["source"], str):
            return 400, "INVALID_FIELD"

    elif event_type == "REMITTANCE_IN":
        if not isinstance(event["source_country"], str):
            return 400, "INVALID_FIELD"

    elif event_type == "LOGIN":
        if not isinstance(event["device_id"], str) or not isinstance(event["geo"], str):
            return 400, "INVALID_FIELD"
        if type(event["success"]) is not bool:
            return 400, "INVALID_FIELD"

    elif event_type == "DEVICE_CHANGE":
        if not isinstance(event["old_device_id"], str) or not isinstance(event["new_device_id"], str):
            return 400, "INVALID_FIELD"

    elif event_type == "PASSWORD_RESET":
        if not isinstance(event["device_id"], str) or not isinstance(event["method"], str):
            return 400, "INVALID_FIELD"

    elif event_type == "BENEFICIARY_ADD":
        err = _validate_beneficiary(event["beneficiary"])
        if err:
            return err

    elif event_type == "ANALYST_VERDICT":
        if not is_strict_int(event["ref_seq"]) or event["ref_seq"] < 1:
            return 400, "INVALID_FIELD"
        if event["verdict"] not in VALID_VERDICTS:
            return 400, "INVALID_FIELD"

    elif event_type == "RULES_UPDATE":
        if not isinstance(event["rules"], dict):
            return 400, "INVALID_FIELD"

    elif event_type == "SESSION_START":
        err = _validate_config(event["config"])
        if err:
            return err

    # 5. Session existence check
    session_id = event["session_id"]
    if event_type != "SESSION_START":
        if session_id not in sessions:
            return 400, "UNKNOWN_SESSION"

        # 6. Account existence check (for money events)
        if event_type in MONEY_TYPES:
            session = sessions[session_id]
            if event["account_id"] not in session.accounts:
                return 400, "UNKNOWN_ACCOUNT"
            if event_type == "TRANSFER" and event["rail"] == "INTERNAL":
                if event["counterparty"]["account_id"] not in session.accounts:
                    return 400, "UNKNOWN_ACCOUNT"

    return None
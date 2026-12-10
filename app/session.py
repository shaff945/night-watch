import asyncio
from typing import Any


def strip_received_at(event: dict[str, Any]) -> dict[str, Any]:
    """Return a shallow copy of the event without 'received_at' for duplicate comparison."""
    return {k: v for k, v in event.items() if k != "received_at"}


class Session:
    def __init__(self, session_id: str, config: dict[str, Any]):
        self.id: str = session_id
        self.config: dict[str, Any] = config
        self.accounts: dict[str, dict[str, Any]] = {}
        for acc in config.get("accounts", []):
            self.accounts[acc["account_id"]] = {
                "customer_id": acc["customer_id"],
                "balance": acc["balance"],
                "frozen": False,
            }
        self.next_seq: int = 1
        # seq -> (payload_without_received_at, response_dict, http_status)
        self.stored: dict[int, tuple[dict[str, Any], dict[str, Any], int]] = {}
        self.given_up: set[int] = set()
        self.history: list[dict[str, Any]] = []
        self.holds: dict[int, dict[str, Any]] = {}
        self.hold_used: dict[str, int] = {}
        self.fraud_payees: set[str] = set()

        # Ruleset stored raw in Phase 1; compiled in Phase 6
        rules_obj = config.get("rules") or {}
        self.rules_raw: dict[str, Any] = rules_obj
        self.rules_compiled: list[dict[str, Any]] | None = None
        self.ruleset_default: dict[str, str] = rules_obj.get(
            "default", {"decision": "APPROVE", "reason": "NONE"}
        )

        # Condition variable (acts as lock now; used for ordering in Phase 2)
        self.cond: asyncio.Condition = asyncio.Condition()


# In-memory store: session_id -> Session (completely isolated per night)
SESSIONS: dict[str, Session] = {}


def get_or_create_session(event: dict[str, Any]) -> tuple[Session | None, tuple[int, str] | None]:
    session_id = event.get("session_id")
    event_type = event.get("type")

    if not isinstance(session_id, str) or not session_id:
        return None, (400, "MISSING_FIELD")

    if session_id in SESSIONS:
        return SESSIONS[session_id], None

    if event_type == "SESSION_START":
        config = event.get("config")
        if not isinstance(config, dict):
            return None, (400, "MISSING_FIELD")
        session = Session(session_id, config)
        SESSIONS[session_id] = session
        return session, None

    return None, (400, "UNKNOWN_SESSION")


async def handle_event(event: dict[str, Any], processor) -> tuple[dict[str, Any], int]:
    """Phase 1 handler: session lookup, per-session lock, idempotency, process."""
    session, err = get_or_create_session(event)
    if err is not None:
        status, code = err
        return {"error": code}, status

    seq = event.get("seq")
    if type(seq) is not int or seq < 1:
        return {"error": "INVALID_FIELD"}, 400

    cleaned = strip_received_at(event)

    async with session.cond:
        # 1. Duplicate check
        if seq in session.stored:
            old_payload, old_resp, old_status = session.stored[seq]
            if old_payload == cleaned:
                return old_resp, old_status
            return {"error": "PAYLOAD_MISMATCH"}, 409

        # 2. Process event (Phase 1: immediate, no out-of-order waiting yet)
        resp, status = processor(session, event)

        # 3. Store response & history
        session.stored[seq] = (cleaned, resp, status)
        if status == 200:
            session.history.append(event)
        session.next_seq = max(session.next_seq, seq + 1)

        return resp, status
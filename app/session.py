import asyncio
import inspect
import time
from typing import Any

from app.validation import validate_event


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

        rules_obj = config.get("rules") or {}
        self.rules_raw: dict[str, Any] = rules_obj
        self.rules_compiled: list[dict[str, Any]] | None = None
        self.ruleset_default: dict[str, str] = rules_obj.get(
            "default", {"decision": "APPROVE", "reason": "NONE"}
        )

        self.cond: asyncio.Condition = asyncio.Condition()


# In-memory store: session_id -> Session (completely isolated per night)
SESSIONS: dict[str, Session] = {}


def get_or_create_session(event: dict[str, Any]) -> Session:
    session_id = event["session_id"]
    if session_id in SESSIONS:
        return SESSIONS[session_id]
    session = Session(session_id, event["config"])
    SESSIONS[session_id] = session
    return session


async def handle_event(event: dict[str, Any], processor) -> tuple[dict[str, Any], int]:
    """Validate first, then order events strictly by seq per session."""
    # Invalid events change NO state and do NOT use up their seq
    err = validate_event(event, SESSIONS)
    if err is not None:
        status, code = err
        return {"error": code}, status

    session = get_or_create_session(event)
    seq = event["seq"]
    cleaned = strip_received_at(event)
    gap_timeout = float(session.config.get("gap_timeout_ms", 1500)) / 1000.0
    max_wait = 6.0  # Stay safely below the 8s HTTP timeout

    async with session.cond:
        # 1. Duplicate check
        if seq in session.stored:
            old_payload, old_resp, old_status = session.stored[seq]
            if old_payload == cleaned:
                return old_resp, old_status
            return {"error": "PAYLOAD_MISMATCH"}, 409

        # 2. Stale check
        if seq < session.next_seq or seq in session.given_up:
            return {"error": "STALE_SEQ"}, 409

        # 3. Wait for my turn in seq order
        start = time.monotonic()
        last_progress_time = start

        while session.next_seq < seq:
            now = time.monotonic()
            if now - start >= max_wait:
                while session.next_seq < seq:
                    session.given_up.add(session.next_seq)
                    session.next_seq += 1
                session.cond.notify_all()
                break

            remaining = gap_timeout - (now - last_progress_time)
            if remaining <= 0:
                session.given_up.add(session.next_seq)
                session.next_seq += 1
                last_progress_time = time.monotonic()
                session.cond.notify_all()
                continue

            wait_time = min(remaining, max_wait - (now - start))
            prev_next = session.next_seq
            try:
                await asyncio.wait_for(session.cond.wait(), timeout=wait_time)
            except asyncio.TimeoutError:
                pass

            if session.next_seq != prev_next:
                last_progress_time = time.monotonic()

            if seq in session.stored:
                old_payload, old_resp, old_status = session.stored[seq]
                if old_payload == cleaned:
                    return old_resp, old_status
                return {"error": "PAYLOAD_MISMATCH"}, 409

            if seq < session.next_seq or seq in session.given_up:
                return {"error": "STALE_SEQ"}, 409

        # 4. My turn: process under session lock, store, and advance next_seq
        if inspect.iscoroutinefunction(processor):
            resp, status = await processor(session, event)
        else:
            resp, status = processor(session, event)

        session.stored[seq] = (cleaned, resp, status)
        if status == 200:
            session.history.append(event)
        session.next_seq += 1
        session.cond.notify_all()

        return resp, status
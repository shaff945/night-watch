from datetime import datetime
from typing import Any


def parse_ts_epoch(ts: str) -> int:
    """Convert 'YYYY-MM-DDTHH:MM:SS+06:00' to integer epoch seconds."""
    return int(datetime.fromisoformat(ts).timestamp())


def get_nested(obj: dict[str, Any], path: str) -> Any:
    """Dotted path lookup (e.g. 'customer.id', 'counterparty.account_id'). Returns None if absent or null."""
    cur: Any = obj
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
        if cur is None:
            return None
    return cur


def query_history(
    history: list[dict[str, Any]],
    types: set[str],
    key: str,
    key_value: Any,
) -> list[dict[str, Any]]:
    """Return past events in seq order matching event type and non-null key value."""
    if key_value is None:
        return []
    out: list[dict[str, Any]] = []
    for ev in history:
        if ev.get("type") not in types:
            continue
        ev_key = get_nested(ev, key)
        if ev_key is None:
            continue
        if type(ev_key) is type(key_value) and ev_key == key_value:
            out.append(ev)
    return out
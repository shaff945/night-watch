from typing import Any

from app.history import get_nested, parse_ts_epoch, query_history
from app.registry import FEATURES, FeatureSpec


def _passes_filter(ev: dict[str, Any], filter_name: str | None) -> bool:
    if filter_name is None:
        return True
    if filter_name == "amount_gte_10000":
        amt = ev.get("amount")
        return type(amt) is int and amt >= 10000
    if filter_name == "amount_lte_100":
        amt = ev.get("amount")
        return type(amt) is int and amt <= 100
    if filter_name == "success_false":
        return ev.get("success") is False
    if filter_name == "success_true":
        return ev.get("success") is True
    if filter_name == "cp_first_seen_null":
        cp = ev.get("counterparty")
        return isinstance(cp, dict) and cp.get("first_seen") is None
    return False


def compute_feature(name: str, event: dict[str, Any], history: list[dict[str, Any]]) -> Any:
    """Generic data-driven computation for every f.* feature defined in app/registry.py."""
    spec: FeatureSpec | None = FEATURES.get(name)
    if spec is None:
        return None

    key_val = get_nested(event, spec.key)
    if key_val is None:
        return None

    t_now = parse_ts_epoch(event["ts"])
    types_set = set(spec.types)

    # Past matching events (in seq order)
    matched = [
        ev for ev in query_history(history, types_set, spec.key, key_val)
        if _passes_filter(ev, spec.filter_name)
    ]

    # Windowless aggregations: last_value & mins_since
    if spec.agg == "last_value":
        if not matched:
            return None
        latest = matched[-1]
        return get_nested(latest, spec.value_field) if spec.value_field else None

    if spec.agg == "mins_since":
        if not matched:
            return None
        latest_ts = parse_ts_epoch(matched[-1]["ts"])
        return (t_now - latest_ts) // 60

    # Windowed aggregations: [t_now - window_min*60, t_now] inclusive on both ends
    win_sec = (spec.window_min or 0) * 60
    t_start = t_now - win_sec
    candidates = [
        ev for ev in matched
        if t_start <= parse_ts_epoch(ev["ts"]) <= t_now
    ]

    if spec.include_current and event.get("type") in types_set and _passes_filter(event, spec.filter_name):
        candidates.append(event)

    if not candidates:
        return spec.default

    if spec.agg == "count":
        return len(candidates)

    if spec.agg == "sum":
        total = 0
        for ev in candidates:
            val = get_nested(ev, spec.value_field) if spec.value_field else None
            if type(val) is int:
                total += val
        return total

    if spec.agg == "max":
        vals = []
        for ev in candidates:
            val = get_nested(ev, spec.value_field) if spec.value_field else None
            if type(val) is int:
                vals.append(val)
        return max(vals) if vals else None

    if spec.agg == "distinct":
        seen: set[tuple[type, Any]] = set()
        for ev in candidates:
            val = get_nested(ev, spec.value_field) if spec.value_field else None
            if val is not None:
                seen.add((type(val), val))
        return len(seen)

    return spec.default
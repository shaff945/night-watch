from dataclasses import dataclass
from typing import Any

OUTGOING_TYPES = ("TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY")

DECISIONS = ("APPROVE", "HOLD", "DECLINE")
REASON_CODES = (
    "ACCOUNT_TAKEOVER",
    "MULE_ACTIVITY",
    "SOCIAL_ENGINEERING_SCAM",
    "CARD_TESTING",
    "DORMANT_REACTIVATION",
    "NONE",
)
OPERATORS = (
    "eq",
    "neq",
    "gt",
    "gte",
    "lt",
    "lte",
    "in",
    "not_in",
    "contains_any",
    "is_missing",
)

BUILTIN_FACTS: dict[str, str] = {
    "account.balance": "Available balance of account_id just before this event (money-out events only).",
    "txn.hour": "Hour on the Dhaka clock when the event happened, 0-23 (money-out events only).",
    "txn.geo_is_home": "Boolean: event.geo == event.customer.home_geo (money-out events carrying geo; missing on others).",
    "txn.amount_pct_of_monthly_avg": "Integer: floor(amount * 100 / max(1, avg_monthly_out)) (money-out events only).",
    "counterparty.is_new": "Boolean: counterparty.first_seen is null (TRANSFER only; missing on all other events).",
    "counterparty.first_seen_days": "Integer: Dhaka calendar days since counterparty.first_seen (missing if null; TRANSFER only).",
    "counterparty.confirmed_fraud": "Boolean: payee confirmed as fraudster by an earlier FRAUD analyst verdict (TRANSFER only).",
    "counterparty.mins_since_beneficiary_add": "Integer: whole minutes rounded down since this customer last added this payee as a beneficiary (missing if never; TRANSFER only).",
}


@dataclass(frozen=True)
class FeatureSpec:
    name: str
    types: tuple[str, ...]
    key: str
    window_min: int | None
    include_current: bool
    agg: str  # count | sum | max | distinct | last_value | mins_since
    value_field: str | None = None
    filter_name: str | None = None  # amount_gte_10000 | amount_lte_100 | success_false | success_true | cp_first_seen_null
    default: Any = 0
    description: str = ""


def _build_features() -> dict[str, FeatureSpec]:
    specs: list[FeatureSpec] = [
        FeatureSpec("f.agents_90m", ("MFS_CASHOUT",), "account_id", 90, True, "distinct", "agent_id", None, 0,
                    "Distinct event.agent_id among MFS_CASHOUT of same account_id in 90m window (current event counts)."),
        FeatureSpec("f.bills_20m", ("BILL_PAY",), "account_id", 20, False, "count", None, None, 0,
                    "Count of earlier BILL_PAY of same account_id in 20m window (current does not count)."),
        FeatureSpec("f.card_cnt_5m", ("CARD_TXN",), "card_id", 5, False, "count", None, None, 0,
                    "Count of earlier CARD_TXN of same card_id in 5m window (current does not count)."),
        FeatureSpec("f.card_count_10m", ("CARD_TXN",), "card_id", 10, False, "count", None, None, 0,
                    "Count of earlier CARD_TXN of same card_id in 10m window (current does not count)."),
        FeatureSpec("f.card_txn_15m", ("CARD_TXN",), "card_id", 15, False, "count", None, None, 0,
                    "Count of earlier CARD_TXN of same card_id in 15m window (current does not count)."),
        FeatureSpec("f.card_30m", ("CARD_TXN",), "card_id", 30, False, "count", None, None, 0,
                    "Count of earlier CARD_TXN of same card_id in 30m window (current does not count)."),
        FeatureSpec("f.card_max_120m", ("CARD_TXN",), "card_id", 120, True, "max", "amount", None, None,
                    "Max event.amount among CARD_TXN of same card_id in 120m window (current event counts)."),
        FeatureSpec("f.card_max_30m", ("CARD_TXN",), "card_id", 30, False, "max", "amount", None, None,
                    "Max event.amount among earlier CARD_TXN of same card_id in 30m window (current does not count)."),
        FeatureSpec("f.cash_count_60m", ("MFS_CASHOUT",), "customer.id", 60, False, "count", None, None, 0,
                    "Count of earlier MFS_CASHOUT of same customer.id in 60m window (current does not count)."),
        FeatureSpec("f.cash_max_45m", ("MFS_CASHOUT",), "account_id", 45, False, "max", "amount", None, None,
                    "Max event.amount among earlier MFS_CASHOUT of same account_id in 45m window (current does not count)."),
        FeatureSpec("f.cashouts_10m", ("MFS_CASHOUT",), "account_id", 10, False, "count", None, None, 0,
                    "Count of earlier MFS_CASHOUT of same account_id in 10m window (current does not count)."),
        FeatureSpec("f.cp_senders_30m", ("TRANSFER",), "counterparty.account_id", 30, True, "distinct", "account_id", None, 0,
                    "Distinct event.account_id among TRANSFER to same counterparty.account_id in 30m window (current event counts)."),
        FeatureSpec("f.cust_amt_60m", ("TRANSFER", "LOGIN"), "customer.id", 60, False, "sum", "amount", None, 0,
                    "Sum of event.amount over earlier TRANSFER or LOGIN of same customer.id in 60m window (skip events without amount; current does not count)."),
        FeatureSpec("f.dev_big_60m", ("TRANSFER", "MFS_CASHOUT"), "device_id", 60, False, "count", None, "amount_gte_10000", 0,
                    "Count of earlier TRANSFER or MFS_CASHOUT of same device_id with amount >= 10000 in 60m window (current does not count)."),
        FeatureSpec("f.dev_fail_30m", ("LOGIN",), "device_id", 30, False, "count", None, "success_false", 0,
                    "Count of earlier failed LOGIN (success == false) of same device_id in 30m window (current does not count)."),
        FeatureSpec("f.dev_people_60m", ("LOGIN", "TRANSFER"), "device_id", 60, False, "distinct", "customer.id", None, 0,
                    "Distinct event.customer.id among earlier LOGIN or TRANSFER of same device_id in 60m window (current does not count)."),
        FeatureSpec("f.devices_60m", ("LOGIN",), "customer.id", 60, False, "distinct", "device_id", None, 0,
                    "Distinct event.device_id among earlier LOGIN of same customer.id in 60m window (current does not count)."),
        FeatureSpec("f.failed_25m", ("LOGIN",), "customer.id", 25, False, "count", None, "success_false", 0,
                    "Count of earlier failed LOGIN (success == false) of same customer.id in 25m window (current does not count)."),
        FeatureSpec("f.last_memo", ("TRANSFER",), "account_id", None, False, "last_value", "memo", None, None,
                    "event.memo of the latest earlier TRANSFER of same account_id (missing if none or no memo)."),
        FeatureSpec("f.last_out_memo", ("TRANSFER", "MFS_CASHOUT"), "account_id", None, False, "last_value", "memo", None, None,
                    "event.memo of the latest earlier TRANSFER or MFS_CASHOUT of same account_id (missing if none or no memo)."),
        FeatureSpec("f.last_reset_method", ("PASSWORD_RESET",), "customer.id", None, False, "last_value", "method", None, None,
                    "event.method of the latest earlier PASSWORD_RESET of same customer.id (missing if none)."),
        FeatureSpec("f.mins_since_device_change", ("DEVICE_CHANGE",), "customer.id", None, False, "mins_since", None, None, None,
                    "Whole minutes rounded down from latest earlier DEVICE_CHANGE of same customer.id (missing if none)."),
        FeatureSpec("f.mins_since_fail", ("LOGIN",), "customer.id", None, False, "mins_since", None, "success_false", None,
                    "Whole minutes rounded down from latest earlier failed LOGIN (success == false) of same customer.id."),
        FeatureSpec("f.mins_since_login", ("LOGIN",), "customer.id", None, False, "mins_since", None, "success_true", None,
                    "Whole minutes rounded down from latest earlier successful LOGIN (success == true) of same customer.id."),
        FeatureSpec("f.mins_since_out", OUTGOING_TYPES, "account_id", None, False, "mins_since", None, None, None,
                    "Whole minutes rounded down from latest earlier outgoing payment (TRANSFER, MFS_CASHOUT, CARD_TXN, BILL_PAY) of same account_id."),
        FeatureSpec("f.mins_since_reset", ("PASSWORD_RESET",), "customer.id", None, False, "mins_since", None, None, None,
                    "Whole minutes rounded down from latest earlier PASSWORD_RESET of same customer.id."),
        FeatureSpec("f.mins_since_sim_swap", ("SIM_SWAP",), "customer.id", None, False, "mins_since", None, None, None,
                    "Whole minutes rounded down from latest earlier SIM_SWAP of same customer.id."),
        FeatureSpec("f.new_device", ("DEVICE_CHANGE",), "customer.id", None, False, "last_value", "new_device_id", None, None,
                    "event.new_device_id of the latest earlier DEVICE_CHANGE of same customer.id (missing if none)."),
        FeatureSpec("f.out_cnt_60m", OUTGOING_TYPES, "account_id", 60, False, "count", None, None, 0,
                    "Count of earlier outgoing payments (TRANSFER, MFS_CASHOUT, CARD_TXN, BILL_PAY) of same account_id in 60m window (current does not count)."),
        FeatureSpec("f.out_new_sum_90m", ("TRANSFER",), "account_id", 90, False, "sum", "amount", "cp_first_seen_null", 0,
                    "Sum of event.amount over earlier TRANSFER of same account_id where counterparty.first_seen is null in 90m window (current does not count)."),
        FeatureSpec("f.out_sum_30m_inc", OUTGOING_TYPES, "account_id", 30, True, "sum", "amount", None, 0,
                    "Sum of event.amount over outgoing payments (4 types) of same account_id in 30m window (current event counts)."),
        FeatureSpec("f.payers_60m", ("TRANSFER",), "counterparty.account_id", 60, False, "distinct", "account_id", None, 0,
                    "Distinct event.account_id among earlier TRANSFER to same counterparty.account_id in 60m window (current does not count)."),
        FeatureSpec("f.senders_15m", ("TRANSFER",), "counterparty.account_id", 15, True, "distinct", "account_id", None, 0,
                    "Distinct event.account_id among TRANSFER to same counterparty.account_id in 15m window (current event counts)."),
        FeatureSpec("f.senders_to_cp_60m", ("TRANSFER",), "counterparty.account_id", 60, True, "distinct", "account_id", None, 0,
                    "Distinct event.account_id among TRANSFER to same counterparty.account_id in 60m window (current event counts)."),
        FeatureSpec("f.small_card_10m", ("CARD_TXN",), "card_id", 10, False, "count", None, "amount_lte_100", 0,
                    "Count of earlier CARD_TXN of same card_id with amount <= 100 in 10m window (current does not count)."),
        FeatureSpec("f.tr_max_60m", ("TRANSFER",), "account_id", 60, False, "max", "amount", None, None,
                    "Max event.amount among earlier TRANSFER of same account_id in 60m window (current does not count)."),
    ]

    for n in (20, 30, 45, 60):
        specs.append(FeatureSpec(
            f"f.failed_logins_{n}m", ("LOGIN",), "customer.id", n, False, "count", None, "success_false", 0,
            f"Count of earlier failed LOGIN (success == false) of same customer.id in {n}m window (current does not count).",
        ))

    for n in (10, 15, 20, 25, 30):
        specs.append(FeatureSpec(
            f"f.out_count_{n}m", OUTGOING_TYPES, "account_id", n, False, "count", None, None, 0,
            f"Count of earlier outgoing payments (TRANSFER, MFS_CASHOUT, CARD_TXN, BILL_PAY) of same account_id in {n}m window (current does not count).",
        ))

    for n in (15, 30, 60, 90):
        specs.append(FeatureSpec(
            f"f.out_sum_{n}m", OUTGOING_TYPES, "account_id", n, False, "sum", "amount", None, 0,
            f"Sum of event.amount over earlier outgoing payments (TRANSFER, MFS_CASHOUT, CARD_TXN, BILL_PAY) of same account_id in {n}m window (current does not count).",
        ))

    return {s.name: s for s in specs}


FEATURES: dict[str, FeatureSpec] = _build_features()


def keyword_table_text() -> str:
    """Generate the full keyword reference table from data for the LLM compiler prompt."""
    lines = ["BUILT-IN FACTS:"]
    for name, desc in BUILTIN_FACTS.items():
        lines.append(f"- {name}: {desc}")
    lines.append("\nFEATURES (f.*):")
    for name in sorted(FEATURES):
        lines.append(f"- {name}: {FEATURES[name].description}")
    lines.append("\nEVENT FIELDS: event.<dotted_path> (e.g. event.type, event.amount, event.account_id, event.rail, event.geo, event.device_id, event.memo, event.agent_id, event.card_id, event.entry_mode, event.biller_category, event.customer.id, event.customer.segment, event.customer.age_band, event.customer.account_age_days, event.customer.last_active_days, event.customer.avg_monthly_out, event.customer.home_geo, event.counterparty.account_id, event.counterparty.bank, event.counterparty.name, event.counterparty.first_seen, event.merchant.id, event.merchant.category, event.merchant.country).")
    return "\n".join(lines)
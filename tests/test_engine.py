import asyncio
import json
from pathlib import Path
import pytest
import httpx

from app.main import app
from app.session import SESSIONS, Session
from app.facts import get_fact


def make_start(
    session_id: str,
    balance: int = 50000,
    gap_timeout_ms: int = 1500,
    hold_capacity: int = 5,
    extra_accounts: list[dict] | None = None,
) -> dict:
    accounts = [{"account_id": "A-1", "customer_id": "C-1", "balance": balance}]
    if extra_accounts:
        accounts.extend(extra_accounts)
    return {
        "session_id": session_id,
        "seq": 1,
        "ts": "2026-12-10T22:00:00+06:00",
        "received_at": "2026-12-10T22:00:00+06:00",
        "type": "SESSION_START",
        "config": {
            "night_start": "2026-12-10T22:00:00+06:00",
            "night_end": "2026-12-11T04:00:00+06:00",
            "hold_capacity_per_hour": hold_capacity,
            "gap_timeout_ms": gap_timeout_ms,
            "accounts": accounts,
            "rules": {
                "version": "R-1",
                "default": {"decision": "APPROVE", "reason": "NONE"},
                "rules": [],
            },
        },
    }


def make_transfer(
    session_id: str,
    seq: int,
    amount: int,
    rail: str = "NPSB",
    cp_id: str = "X-1",
) -> dict:
    sec = f"{seq:02d}" if seq < 60 else "59"
    return {
        "session_id": session_id,
        "seq": seq,
        "ts": f"2026-12-10T22:01:{sec}+06:00",
        "received_at": f"2026-12-10T22:01:{sec}+06:00",
        "type": "TRANSFER",
        "customer": {
            "id": "C-1",
            "segment": "SALARIED",
            "age_band": "26-35",
            "account_age_days": 500,
            "last_active_days": 1,
            "avg_monthly_out": 20000,
            "home_geo": "Dhaka",
        },
        "account_id": "A-1",
        "amount": amount,
        "rail": rail,
        "device_id": "D-1",
        "geo": "Dhaka",
        "counterparty": {
            "account_id": cp_id,
            "bank": "Test Bank",
            "name": "Receiver",
            "first_seen": None,
        },
    }


def make_verdict(session_id: str, seq: int, ref_seq: int, verdict: str) -> dict:
    sec = f"{seq:02d}" if seq < 60 else "59"
    return {
        "session_id": session_id,
        "seq": seq,
        "ts": f"2026-12-10T22:02:{sec}+06:00",
        "received_at": f"2026-12-10T22:02:{sec}+06:00",
        "type": "ANALYST_VERDICT",
        "ref_seq": ref_seq,
        "verdict": verdict,
    }


@pytest.mark.anyio
async def test_out_of_order_and_gap_timeout_and_stale():
    SESSIONS.clear()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        r1 = await client.post("/decide", json=make_start("S-OOO", balance=50000, gap_timeout_ms=500))
        assert r1.status_code == 200

        async def send_delayed(payload, delay):
            await asyncio.sleep(delay)
            return await client.post("/decide", json=payload)

        r3, r2 = await asyncio.gather(
            send_delayed(make_transfer("S-OOO", 3, 30000), 0.0),
            send_delayed(make_transfer("S-OOO", 2, 30000), 0.05),
        )
        assert r2.json()["decision"] == "APPROVE"
        assert r2.json()["balance_after"] == 20000
        assert r3.json()["decision"] == "DECLINE"
        assert r3.json()["reason_codes"] == ["INSUFFICIENT_FUNDS"]

        r5 = await client.post("/decide", json=make_transfer("S-OOO", 5, 5000))
        assert r5.status_code == 200
        assert r5.json()["decision"] == "APPROVE"
        assert r5.json()["balance_after"] == 15000

        r4_late = await client.post("/decide", json=make_transfer("S-OOO", 4, 5000))
        assert r4_late.status_code == 409
        assert r4_late.json() == {"error": "STALE_SEQ"}


@pytest.mark.anyio
async def test_30_parallel_withdrawals_no_negative_balance():
    SESSIONS.clear()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        await client.post("/decide", json=make_start("S-CONC", balance=50000, gap_timeout_ms=1500))
        tasks = [
            client.post("/decide", json=make_transfer("S-CONC", seq, 5000))
            for seq in range(2, 32)
        ]
        responses = await asyncio.gather(*tasks)
        approves = [r.json() for r in responses if r.json()["decision"] == "APPROVE"]
        declines = [r.json() for r in responses if r.json()["decision"] == "DECLINE"]
        assert len(approves) == 10
        assert len(declines) == 20
        assert SESSIONS["S-CONC"].accounts["A-1"]["balance"] == 0


@pytest.mark.anyio
async def test_validation_errors_and_seq_not_consumed():
    SESSIONS.clear()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        r = await client.post("/decide", content=b"{bad json", headers={"Content-Type": "application/json"})
        assert r.status_code == 400 and r.json() == {"error": "MALFORMED_JSON"}

        r = await client.post("/decide", json=make_transfer("S-NOPE", 2, 1000))
        assert r.status_code == 400 and r.json() == {"error": "UNKNOWN_SESSION"}

        await client.post("/decide", json=make_start("S-VAL"))

        bad = make_transfer("S-VAL", 2, 1000)
        bad["type"] = "WIRE_TRANSFER"
        r = await client.post("/decide", json=bad)
        assert r.status_code == 400 and r.json() == {"error": "UNKNOWN_TYPE"}

        bad = make_transfer("S-VAL", 2, 1000)
        bad["amount"] = None
        r = await client.post("/decide", json=bad)
        assert r.status_code == 400 and r.json() == {"error": "MISSING_FIELD"}

        for mutator in [
            lambda e: e.__setitem__("amount", True),
            lambda e: e.__setitem__("amount", -500),
            lambda e: e.__setitem__("rail", "SWIFT"),
            lambda e: e.__setitem__("ts", "2026-12-10 22:00:00"),
        ]:
            bad = make_transfer("S-VAL", 2, 1000)
            mutator(bad)
            r = await client.post("/decide", json=bad)
            assert r.status_code == 400 and r.json() == {"error": "INVALID_FIELD"}

        bad = make_transfer("S-VAL", 2, 1000)
        bad["account_id"] = "A-999"
        r = await client.post("/decide", json=bad)
        assert r.status_code == 400 and r.json() == {"error": "UNKNOWN_ACCOUNT"}

        bad = make_transfer("S-VAL", 2, 1000)
        bad["rail"] = "INTERNAL"
        bad["counterparty"]["account_id"] = "A-999"
        r = await client.post("/decide", json=bad)
        assert r.status_code == 400 and r.json() == {"error": "UNKNOWN_ACCOUNT"}

        good = make_transfer("S-VAL", 2, 1000)
        r = await client.post("/decide", json=good)
        assert r.status_code == 200 and r.json()["decision"] == "APPROVE"


@pytest.mark.anyio
async def test_ledger_holds_capacity_and_verdicts(monkeypatch):
    SESSIONS.clear()
    monkeypatch.setenv("FORCE_HOLD", "1")
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        await client.post(
            "/decide",
            json=make_start(
                "S-LED",
                balance=50000,
                hold_capacity=2,
                extra_accounts=[{"account_id": "A-2", "customer_id": "C-2", "balance": 10000}],
            ),
        )

        r2 = await client.post("/decide", json=make_transfer("S-LED", 2, 10000, rail="INTERNAL", cp_id="A-2"))
        assert r2.json()["decision"] == "HOLD"
        assert r2.json()["balance_after"] == 40000
        assert SESSIONS["S-LED"].accounts["A-2"]["balance"] == 10000

        r3 = await client.post("/decide", json=make_verdict("S-LED", 3, 2, "LEGIT"))
        assert r3.json()["decision"] == "ACK"
        assert SESSIONS["S-LED"].accounts["A-1"]["balance"] == 40000
        assert SESSIONS["S-LED"].accounts["A-2"]["balance"] == 20000

        r4 = await client.post("/decide", json=make_transfer("S-LED", 4, 5000, rail="NPSB", cp_id="X-BAD"))
        assert r4.json()["decision"] == "HOLD"
        assert r4.json()["balance_after"] == 35000

        await client.post("/decide", json=make_verdict("S-LED", 5, 4, "FRAUD"))
        assert SESSIONS["S-LED"].accounts["A-1"]["balance"] == 40000
        assert "X-BAD" in SESSIONS["S-LED"].fraud_payees

        r6 = await client.post("/decide", json=make_transfer("S-LED", 6, 3000))
        assert r6.json()["decision"] == "APPROVE"
        assert r6.json()["reason_codes"] == ["HOLD_CAPACITY_EXCEEDED"]
        assert r6.json()["matched_rules"] == ["TEST-HOLD"]
        assert r6.json()["balance_after"] == 37000


def test_night_0_features_and_facts():
    data = json.loads(Path("data/Night_Watch_Night_0.json").read_text(encoding="utf-8"))
    events_by_seq = {d["event"]["seq"]: d["event"] for d in data["deliveries"]}

    session = Session("S-014", events_by_seq[1]["config"])
    for seq in (1, 2, 3, 4, 5):
        session.history.append(events_by_seq[seq])

    ev6 = events_by_seq[6]
    assert get_fact("f.mins_since_sim_swap", ev6, session) == 15
    assert get_fact("f.out_count_10m", ev6, session) == 0
    assert get_fact("f.failed_logins_45m", ev6, session) == 2
    assert get_fact("counterparty.is_new", ev6, session) is True
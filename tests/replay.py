import asyncio
import json
import sys
from pathlib import Path
import httpx


def compare_response(expected_status: int, expected_body: dict, actual_status: int, actual_body: dict) -> list[str]:
    errors = []
    if actual_status != expected_status:
        errors.append(f"status expected {expected_status}, got {actual_status} ({actual_body})")
        return errors

    for key, exp_val in expected_body.items():
        if key == "explanation":
            if not isinstance(actual_body.get("explanation"), str):
                errors.append("explanation missing or not a string")
            continue
        act_val = actual_body.get(key)
        if act_val != exp_val:
            errors.append(f"field '{key}': expected {exp_val!r}, got {act_val!r}")

    return errors


async def send_delivery(client: httpx.AsyncClient, base_url: str, delivery: dict, delay: float = 0.0):
    if delay > 0:
        await asyncio.sleep(delay)
    res = await client.post(f"{base_url}/decide", json=delivery["event"])
    return delivery, res.status_code, res.json()


async def run_replay(base_url: str, json_path: str):
    data = json.loads(Path(json_path).read_text(encoding="utf-8"))
    deliveries = data["deliveries"]
    waves = [w for w in data.get("waves", []) if w.get("kind") == "ooo"]

    results = []
    idx = 0
    ooo_wave_idx = 0

    async with httpx.AsyncClient(timeout=10.0) as client:
        while idx < len(deliveries):
            d = deliveries[idx]
            if d.get("wave") != "ooo":
                res = await send_delivery(client, base_url, d)
                results.append(res)
                idx += 1
            else:
                # Collect contiguous out-of-order block
                block_id = d.get("block")
                group = []
                while idx < len(deliveries) and deliveries[idx].get("wave") == "ooo" and deliveries[idx].get("block") == block_id:
                    group.append(deliveries[idx])
                    idx += 1

                # Reorder according to waves[ooo_wave_idx]["order"] if available
                if ooo_wave_idx < len(waves):
                    order = waves[ooo_wave_idx].get("order", [])
                    by_seq = {item["event"]["seq"]: item for item in group}
                    ordered_group = [by_seq[s] for s in order if s in by_seq]
                    for item in group:
                        if item not in ordered_group:
                            ordered_group.append(item)
                else:
                    ordered_group = group
                ooo_wave_idx += 1

                # Send concurrently with ~50 ms stagger
                tasks = [
                    send_delivery(client, base_url, item, delay=0.05 * i)
                    for i, item in enumerate(ordered_group)
                ]
                wave_results = await asyncio.gather(*tasks)
                results.extend(wave_results)

    passed = 0
    for delivery, act_status, act_body in results:
        seq = delivery["event"]["seq"]
        etype = delivery["event"]["type"]
        errs = compare_response(delivery["status"], delivery["body"], act_status, act_body)
        if not errs:
            print(f"[PASS] seq={seq} ({etype})")
            passed += 1
        else:
            print(f"[FAIL] seq={seq} ({etype}): " + "; ".join(errs))

    print(f"\nSummary: {passed}/{len(results)} passed.")
    return passed == len(results)


if __name__ == "__main__":
    url = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
    ok = asyncio.run(run_replay(url, "data/Night_Watch_Night_0.json"))
    sys.exit(0 if ok else 1)
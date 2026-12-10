import json
import logging
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.session import handle_event
from app.pipeline import process_event

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("night_watch")

app = FastAPI(title="Night Watch")


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.post("/decide")
async def decide(request: Request):
    # Parse raw JSON safely
    try:
        raw_body = await request.body()
        event = json.loads(raw_body)
    except Exception:
        return JSONResponse(status_code=400, content={"error": "MALFORMED_JSON"})

    if not isinstance(event, dict):
        return JSONResponse(status_code=400, content={"error": "MALFORMED_JSON"})

    # Never return HTTP 500
    try:
        resp, status = await handle_event(event, process_event)
        return JSONResponse(status_code=status, content=resp)
    except Exception as exc:
        logger.exception("Unhandled error in /decide: %s", exc)
        return JSONResponse(
            status_code=200,
            content={
                "decision": "ACK",
                "reason_codes": ["NONE"],
                "matched_rules": [],
                "actions": [],
            },
        )
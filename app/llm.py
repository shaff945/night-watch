import logging
import os
import httpx

logger = logging.getLogger("night_watch.llm")


async def call_llm(system: str, user: str) -> str:
    """Call Gemini API via httpx with temperature=0, JSON output, and fast model fallback."""
    api_key = os.getenv("LLM_API_KEY") or os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("Missing LLM_API_KEY environment variable")

    primary = os.getenv("LLM_MODEL", "gemini-2.5-flash-lite")
    models = [primary]
    for fallback in ("gemini-2.5-flash", "gemini-2.5-pro"):
        if fallback not in models:
            models.append(fallback)

    payload = {
        "system_instruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": user}]}],
        "generationConfig": {
            "temperature": 0,
            "responseMimeType": "application/json",
        },
    }

    errors: list[str] = []
    async with httpx.AsyncClient(timeout=6.5) as client:
        for model in models:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
            try:
                resp = await client.post(
                    url,
                    headers={
                        "Content-Type": "application/json",
                        "x-goog-api-key": api_key,
                    },
                    json=payload,
                )
                resp.raise_for_status()
                data = resp.json()
                return data["candidates"][0]["content"]["parts"][0]["text"]
            except Exception as exc:
                errors.append(f"{model}: {exc}")
                logger.warning("Model %s failed: %s", model, exc)
                continue

    raise RuntimeError("All Gemini models failed: " + " | ".join(errors))
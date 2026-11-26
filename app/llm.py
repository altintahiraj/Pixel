"""LLM wrapper. One function, three providers: gemini | groq | mock.

Mock mode reads cached responses from data/llm_cache/<key>.json so the demo never needs the network.
Every live response is also written to the cache, so a successful live run can be replayed offline.
"""
import hashlib
import json
import os
from pathlib import Path

CACHE = Path(__file__).resolve().parent.parent / "data" / "llm_cache"


def _key(prompt: str) -> str:
    return hashlib.sha256(prompt.encode()).hexdigest()[:16]


def complete_json(prompt: str, schema_hint: str = "") -> dict:
    """Ask the LLM for a JSON answer. Returns the parsed dict."""
    provider = os.getenv("LLM_PROVIDER", "mock")
    key = _key(prompt)
    cached = CACHE / f"{key}.json"

    if provider == "mock":
        if cached.exists():
            return json.loads(cached.read_text())
        raise RuntimeError(f"No cached response for prompt {key}; run once with a live provider")

    if provider == "gemini":
        from google import genai  # imported lazily so mock mode needs no key
        try:
            client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
            resp = client.models.generate_content(
                model=os.getenv("GEMINI_MODEL", "gemini-2.5-flash"),
                contents=prompt,
                config={"response_mime_type": "application/json", "temperature": 0},
            )
            result = json.loads(resp.text)
        except Exception:
            if cached.exists():  # network or quota problem during the demo: fall back to the saved answer
                return json.loads(cached.read_text())
            raise
    elif provider == "groq":
        raise NotImplementedError("TODO: Groq backup provider")
    else:
        raise ValueError(f"Unknown LLM_PROVIDER {provider}")

    CACHE.mkdir(exist_ok=True)
    cached.write_text(json.dumps(result, indent=2))
    return result

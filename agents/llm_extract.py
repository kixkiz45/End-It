"""Optional AI step: have Claude read a news/Telegram report and pull out
structured facts (is it a real incident? where? what? how many?).

Enabled only when the `anthropic` package is installed and credentials are
available (`ant auth login`, or ANTHROPIC_API_KEY). Without it the agent falls
back to the rule-based classifier, so nothing breaks.
"""
import json
import os

MODEL = os.environ.get("BB_MODEL", "claude-opus-5-5")

SCHEMA = {
    "type": "object",
    "properties": {
        "is_incident": {"type": "boolean", "description": "A specific violent/security event in West Africa (not opinion, ad, or general commentary)"},
        "event_date": {"type": ["string", "null"], "description": "YYYY-MM-DD of the event if stated, else null"},
        "country": {"type": ["string", "null"]},
        "state": {"type": ["string", "null"], "description": "Nigerian state (or region elsewhere)"},
        "lga": {"type": ["string", "null"], "description": "Local Government Area"},
        "village": {"type": ["string", "null"]},
        "attack_type": {"type": ["string", "null"], "enum": ["killing", "kidnapping", "attack", "bombing", "arson", "gunfire",
                                                               "cattle_rustling", "displacement", "military_op", "report", None]},
        "actors": {"type": "array", "items": {"type": "string"}},
        "killed": {"type": ["integer", "null"]},
        "kidnapped": {"type": ["integer", "null"]},
        "summary": {"type": "string", "description": "One plain sentence"},
    },
    "required": ["is_incident", "event_date", "country", "state", "lga", "village", "attack_type",
                 "actors", "killed", "kidnapped", "summary"],
    "additionalProperties": False,
}

SYSTEM = ("You extract facts from security reports about northern Nigeria and West Africa for a "
          "humanitarian early-warning map. Only state what the text says; use null when unsure. "
          "Reports are often in Nigerian Pidgin or informal English.")


def available():
    try:
        import anthropic  # noqa: F401
    except ImportError:
        return False
    return os.environ.get("BB_LLM", "1") != "0"


_client = None


def extract(text):
    """Return the extracted dict, or None if the model declined or failed."""
    global _client
    import anthropic
    if _client is None:
        _client = anthropic.Anthropic()
    try:
        resp = _client.beta.messages.create(
            model=MODEL,
            max_tokens=2000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",   # if the model declines, the API retries on a fallback model
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
            system=SYSTEM,
            messages=[{"role": "user", "content": f"Report:\n{text[:6000]}"}],
        )
    except anthropic.RateLimitError:
        return None
    except anthropic.APIStatusError as e:
        print("  [llm] API error", e.status_code)
        return None
    except anthropic.APIConnectionError:
        print("  [llm] connection error")
        return None
    if resp.stop_reason == "refusal":
        return None
    txt = next((b.text for b in resp.content if b.type == "text"), None)
    return json.loads(txt) if txt else None

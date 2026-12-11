"""Shared helpers for parsing structured JSON from small local LLMs."""

import json
import re
from typing import Any, Dict, Optional


def extract_json_object(raw_text: str) -> Optional[Dict[str, Any]]:
    """Best-effort extraction of a JSON object from LLM text output."""
    text = raw_text.strip()
    if not text:
        return None

    # Strip markdown code fences if present
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if fenced:
        text = fenced.group(1).strip()

    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    # Fallback: locate outermost braces
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        try:
            parsed = json.loads(text[start : end + 1])
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            return None

    return None

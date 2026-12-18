"""Groq chat client returning schema-validated JSON. Never executes model output."""
import json
import logging
import re
import time

import requests
from django.conf import settings

from .schema import SchemaError, validate

log = logging.getLogger(__name__)
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"


class LLMUnavailable(Exception):
    """No API key configured."""


class LLMError(Exception):
    """Provider or output error."""


class LLMClient:
    def __init__(self, api_key: str, model: str):
        self.api_key, self.model = api_key, model
        self.tokens_in = 0
        self.tokens_out = 0

    def chat_json(self, system: str, user: str, schema: dict, max_tokens: int = 1800, temperature: float = 0.2):
        msgs = [{"role": "system", "content": system + "\nRespond with a single JSON object and nothing else."},
                {"role": "user", "content": user}]
        last_err = None
        for attempt in range(2):
            raw = self._post(msgs, max_tokens, temperature)
            try:
                data = json.loads(self._strip(raw))
                return validate(data, schema)
            except (ValueError, SchemaError) as exc:
                last_err = exc
                msgs += [{"role": "assistant", "content": raw[:2000]},
                         {"role": "user", "content": f"That response was invalid ({exc}). Return corrected JSON only."}]
        raise LLMError(f"The AI model returned output that failed validation: {last_err}")

    @staticmethod
    def _strip(raw: str) -> str:
        raw = raw.strip()
        m = re.match(r"^```(?:json)?\s*(.*?)\s*```$", raw, re.S)
        return m.group(1) if m else raw

    def _post(self, messages, max_tokens, temperature):
        body_json = {"model": self.model, "messages": messages, "temperature": temperature,
                     "max_tokens": max_tokens, "response_format": {"type": "json_object"}}
        for attempt in range(4):
            r = self._send(body_json)
            if r.status_code == 429:
                # Groq says how long to wait. Long waits mean a daily limit, so stop there.
                try:
                    wait = float(r.headers.get("retry-after"))
                except (AttributeError, TypeError, ValueError):
                    wait = 5.0 * (attempt + 1)
                if attempt < 3 and wait <= 45:
                    time.sleep(wait + 0.5)
                    continue
            elif r.status_code == 400 and "response_format" in body_json:
                body_json.pop("response_format")  # JSON mode can reject a reply; the schema check still applies
                continue
            break
        return self._read(r)

    def _send(self, body_json):
        try:
            return requests.post(GROQ_URL, headers={"Authorization": f"Bearer {self.api_key}"}, timeout=60, json=body_json)
        except requests.RequestException as exc:
            raise LLMError(f"Could not reach Groq: {exc.__class__.__name__}")
    def _read(self, r):
        if r.status_code == 401:
            raise LLMError("Groq rejected the API key (401).")
        if r.status_code == 429:
            raise LLMError("Groq rate limit reached (429). Retry shortly.")
        if r.status_code >= 400:
            raise LLMError(f"Groq returned HTTP {r.status_code}.")
        body = r.json()
        usage = body.get("usage") or {}
        self.tokens_in += usage.get("prompt_tokens", 0)
        self.tokens_out += usage.get("completion_tokens", 0)
        try:
            return body["choices"][0]["message"]["content"]
        except (KeyError, IndexError):
            raise LLMError("Groq returned an empty response.")


def get_llm(user):
    """Return an LLMClient using the server key, or None when unconfigured."""
    if not settings.GROQ_API_KEY:
        return None
    return LLMClient(settings.GROQ_API_KEY, settings.GROQ_MODEL)

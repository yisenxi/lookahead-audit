"""Minimal OpenAI-compatible chat client (stdlib + requests only)."""
from __future__ import annotations

import time

import requests


def chat(base_url: str, api_key: str, model: str, messages: list[dict],
         temperature: float = 0.0, max_tokens: int = 32, timeout: int = 60,
         retries: int = 3) -> str:
    url = base_url.rstrip("/") + "/chat/completions"
    body = {"model": model, "messages": messages, "temperature": temperature,
            "max_tokens": max_tokens}
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    last = None
    for attempt in range(retries):
        try:
            resp = requests.post(url, json=body, headers=headers, timeout=timeout)
            if resp.status_code >= 400:
                raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:300]}")
            payload = resp.json()
            return payload["choices"][0]["message"]["content"]
        except RuntimeError:
            raise
        except Exception as exc:  # noqa: BLE001
            last = exc
            time.sleep(1.0 * (attempt + 1))
    raise RuntimeError(f"chat failed for {model}: {last}")

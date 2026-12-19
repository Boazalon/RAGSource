"""Minimal OpenRouter chat client (D-011): one configured model, bounded retries, no fallback."""
import json
import logging
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass

log = logging.getLogger("ragsource.llm")
BASE_URL = "https://openrouter.ai/api/v1/chat/completions"
DEFAULT_MODEL = "google/gemma-4-31b-it:free"
RETRYABLE = {429, 500, 502, 503, 504}


class LLMError(Exception):
    """The model call failed after the allowed attempts. The message never contains the key."""


@dataclass(frozen=True)
class LLMResponse:
    text: str
    model: str  # model id reported by the provider
    prompt_tokens: int
    completion_tokens: int
    elapsed_seconds: float
    attempts: int


def urllib_transport(url, headers, body, timeout):
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


class OpenRouterClient:
    def __init__(self, api_key=None, model=DEFAULT_MODEL, timeout=60, max_retries=2,
                 transport=urllib_transport, sleep=time.sleep, url=BASE_URL):
        self._api_key = api_key or os.environ.get("OPENROUTER_API_KEY", "")
        if not self._api_key:
            raise LLMError("OPENROUTER_API_KEY is not set")
        self.model, self.timeout, self.max_retries = model, timeout, max_retries
        self._transport, self._sleep, self._url = transport, sleep, url

    def complete(self, messages, max_tokens=500, temperature=0, seed=None):
        """Send one chat request. Retries only 429/5xx, at most ``max_retries`` times, each counted."""
        payload = {"model": self.model, "messages": messages, "max_tokens": max_tokens,
                   "temperature": temperature, "response_format": {"type": "json_object"}}
        if seed is not None:
            payload["seed"] = seed
        body = json.dumps(payload).encode("utf8")
        headers = {"Content-Type": "application/json", "Authorization": f"Bearer {self._api_key}"}
        started = time.perf_counter()
        for attempt in range(1, self.max_retries + 2):
            try:
                status, raw = self._transport(self._url, headers, body, self.timeout)
            except OSError as error:  # network failure or timeout
                status, raw = None, str(error).encode()
            log.info("llm call model=%s attempt=%d status=%s", self.model, attempt, status)
            if status == 200:
                return self._parse(raw, time.perf_counter() - started, attempt)
            if status in RETRYABLE or status is None:
                if attempt <= self.max_retries:
                    self._sleep(2 ** (attempt - 1))
                    continue
            raise LLMError(f"model call failed after {attempt} attempt(s): status={status} {raw[:200]!r}")

    def _parse(self, raw, elapsed, attempts):
        try:
            data = json.loads(raw)
            usage = data.get("usage") or {}
            return LLMResponse(text=data["choices"][0]["message"]["content"] or "",
                               model=data.get("model", self.model),
                               prompt_tokens=int(usage.get("prompt_tokens", 0)),
                               completion_tokens=int(usage.get("completion_tokens", 0)),
                               elapsed_seconds=elapsed, attempts=attempts)
        except (ValueError, KeyError, IndexError, TypeError) as error:
            raise LLMError(f"unexpected response shape: {error!r}") from error

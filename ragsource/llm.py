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
DEFAULT_MODEL = "google/gemma-4-31b-it"  # paid ID fixed for both methods (D-013); no :free suffix, no fallback
RETRYABLE = {429, 500, 502, 503, 504}


class LLMError(Exception):
    """The model call failed after the allowed attempts. The message never contains the key.

    ``status`` is None for network errors; ``retry_after`` (seconds) is None when the provider
    sent none; ``elapsed`` and ``attempts`` are measured even though the call failed.
    """

    def __init__(self, message, status=None, retry_after=None, elapsed=None, attempts=0):
        super().__init__(message)
        self.status, self.retry_after, self.elapsed, self.attempts = status, retry_after, elapsed, attempts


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
            return response.status, response.read(), {k.lower(): v for k, v in response.headers.items()}
    except urllib.error.HTTPError as error:
        return error.code, error.read(), {k.lower(): v for k, v in error.headers.items()}


def _retry_after(headers):
    """Seconds from a numeric Retry-After header, else None (HTTP-date form is treated as unavailable)."""
    value = (headers or {}).get("retry-after", "")
    return int(value) if value.strip().isdigit() else None


class RequestCapExceeded(RuntimeError):
    """The per-question cap on HTTP requests was reached; nothing was sent."""


class RequestCap:
    """Transport wrapper that allows at most ``max_requests`` HTTP requests between two ``reset()`` calls.

    Every request counts, including retries after 429/5xx and the re-ask after invalid JSON, because
    the client's retries happen inside the transport calls. The cap is checked before sending.
    """

    def __init__(self, max_requests, inner=urllib_transport):
        self.max_requests, self._inner, self.count = max_requests, inner, 0

    def reset(self):
        self.count = 0

    def __call__(self, url, headers, body, timeout):
        if self.count >= self.max_requests:
            log.warning("request cap reached: %d of %d requests already sent for this question", self.count, self.max_requests)
            raise RequestCapExceeded(f"request cap of {self.max_requests} per question reached; no further request was sent")
        self.count += 1
        return self._inner(url, headers, body, timeout)


class OpenRouterClient:
    def __init__(self, api_key=None, model=DEFAULT_MODEL, timeout=60, max_retries=2, max_wait=30,
                 transport=urllib_transport, sleep=time.sleep, url=BASE_URL):
        self._api_key = api_key or os.environ.get("OPENROUTER_API_KEY", "")
        if not self._api_key:
            raise LLMError("OPENROUTER_API_KEY is not set")
        self.model, self.timeout, self.max_retries, self.max_wait = model, timeout, max_retries, max_wait
        self._transport, self._sleep, self._url = transport, sleep, url

    def complete(self, messages, max_tokens=500, temperature=0, seed=None):
        """Send one chat request. Retries only 429/5xx, at most ``max_retries`` times, each counted.

        A ``Retry-After`` of up to ``max_wait`` seconds is honoured; a longer one (or none beyond
        the plain backoff) is not waited for and the failure is raised with ``retry_after`` set.
        """
        payload = {"model": self.model, "messages": messages, "max_tokens": max_tokens,
                   "temperature": temperature, "response_format": {"type": "json_object"}}
        if seed is not None:
            payload["seed"] = seed
        body = json.dumps(payload).encode("utf8")
        headers = {"Content-Type": "application/json", "Authorization": f"Bearer {self._api_key}"}
        started = time.perf_counter()
        for attempt in range(1, self.max_retries + 2):
            try:
                status, raw, *rest = self._transport(self._url, headers, body, self.timeout)
                response_headers = rest[0] if rest else {}
            except OSError as error:  # network failure or timeout
                status, raw, response_headers = None, str(error).encode(), {}
            elapsed = time.perf_counter() - started
            retry_after = _retry_after(response_headers)
            log.info("llm call model=%s attempt=%d status=%s elapsed=%.2fs retry_after=%s", self.model, attempt,
                     status, elapsed, "unavailable" if retry_after is None else retry_after)
            if status == 200:
                return self._parse(raw, elapsed, attempt)
            if (status in RETRYABLE or status is None) and attempt <= self.max_retries:
                wait = retry_after if retry_after is not None else 2 ** (attempt - 1)
                if wait <= self.max_wait:
                    self._sleep(wait)
                    continue
            raise LLMError(f"model call failed after {attempt} attempt(s): status={status} {raw[:200]!r}",
                           status=status, retry_after=retry_after, elapsed=elapsed, attempts=attempt)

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

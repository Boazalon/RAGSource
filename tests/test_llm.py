"""LLM client tests with a fake transport: no network, no key."""
import json
import unittest

from ragsource.llm import LLMError, OpenRouterClient

OK_BODY = json.dumps({"model": "google/gemma-4-31b-it:free", "usage": {"prompt_tokens": 120, "completion_tokens": 30},
                      "choices": [{"message": {"content": "{\"x\": 1}"}}]}).encode()
SECRET = "sk-or-SECRET-VALUE"


class Transport:
    def __init__(self, *replies):
        self.replies, self.requests = list(replies), []

    def __call__(self, url, headers, body, timeout):
        self.requests.append((url, headers, json.loads(body), timeout))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def client(transport, **kw):
    return OpenRouterClient(api_key=SECRET, transport=transport, sleep=lambda s: None, **kw)


class OpenRouterClientTests(unittest.TestCase):
    def test_success_returns_text_usage_and_one_attempt(self):
        t = Transport((200, OK_BODY))
        r = client(t).complete([{"role": "user", "content": "hi"}])
        self.assertEqual((r.text, r.prompt_tokens, r.completion_tokens, r.attempts), ('{"x": 1}', 120, 30, 1))

    def test_request_uses_exactly_the_configured_model_and_no_fallback_list(self):
        t = Transport((200, OK_BODY))
        client(t).complete([{"role": "user", "content": "hi"}], seed=7)
        _, headers, payload, timeout = t.requests[0]
        self.assertEqual(payload["model"], "google/gemma-4-31b-it:free")
        self.assertEqual((payload["temperature"], payload["seed"], timeout), (0, 7, 60))
        self.assertNotIn("models", payload)
        self.assertNotIn("route", payload)
        self.assertEqual(headers["Authorization"], f"Bearer {SECRET}")

    def test_retries_429_and_5xx_then_succeeds_and_counts_attempts(self):
        t = Transport((429, b"slow down"), (503, b"down"), (200, OK_BODY))
        r = client(t).complete([])
        self.assertEqual((r.attempts, len(t.requests)), (3, 3))

    def test_gives_up_after_max_retries_without_leaking_the_key(self):
        t = Transport((429, b"a"), (429, b"b"), (429, b"c"))
        with self.assertRaises(LLMError) as ctx:
            client(t).complete([])
        self.assertEqual(len(t.requests), 3)
        self.assertNotIn(SECRET, str(ctx.exception))

    def test_client_error_is_not_retried(self):
        t = Transport((400, b"bad request"), (200, OK_BODY))
        with self.assertRaises(LLMError):
            client(t).complete([])
        self.assertEqual(len(t.requests), 1)

    def test_network_error_is_retried(self):
        t = Transport(TimeoutError("timed out"), (200, OK_BODY))
        self.assertEqual(client(t).complete([]).attempts, 2)

    def test_unexpected_response_shape_raises(self):
        with self.assertRaises(LLMError):
            client(Transport((200, b'{"choices": []}'))).complete([])

    def test_missing_key_raises(self):
        import os
        old = os.environ.pop("OPENROUTER_API_KEY", None)
        try:
            with self.assertRaises(LLMError):
                OpenRouterClient(transport=Transport())
        finally:
            if old is not None:
                os.environ["OPENROUTER_API_KEY"] = old


if __name__ == "__main__":
    unittest.main()

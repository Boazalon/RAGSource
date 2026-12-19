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
        self.assertEqual(payload["model"], "google/gemma-4-31b-it")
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

    def test_retry_after_within_limit_is_honoured(self):
        waits = []
        t = Transport((429, b"x", {"retry-after": "7"}), (200, OK_BODY))
        c = OpenRouterClient(api_key=SECRET, transport=t, sleep=waits.append)
        self.assertEqual(c.complete([]).attempts, 2)
        self.assertEqual(waits, [7])

    def test_retry_after_beyond_limit_is_not_waited_for_and_is_reported(self):
        waits = []
        t = Transport((429, b"x", {"retry-after": "600"}), (200, OK_BODY))
        c = OpenRouterClient(api_key=SECRET, transport=t, sleep=waits.append, max_wait=30)
        with self.assertRaises(LLMError) as ctx:
            c.complete([])
        self.assertEqual((waits, len(t.requests)), ([], 1))
        self.assertEqual((ctx.exception.status, ctx.exception.retry_after, ctx.exception.attempts), (429, 600, 1))

    def test_failed_call_still_reports_elapsed_time_and_missing_retry_after_as_none(self):
        with self.assertRaises(LLMError) as ctx:
            client(Transport((400, b"bad")), max_retries=0).complete([])
        self.assertIsNone(ctx.exception.retry_after)
        self.assertGreaterEqual(ctx.exception.elapsed, 0)

    def test_zero_retries_means_exactly_one_request(self):
        t = Transport((429, b"x"), (200, OK_BODY))
        with self.assertRaises(LLMError):
            client(t, max_retries=0).complete([])
        self.assertEqual(len(t.requests), 1)

    def test_missing_key_raises(self):
        import os
        old = os.environ.pop("OPENROUTER_API_KEY", None)
        try:
            with self.assertRaises(LLMError):
                OpenRouterClient(transport=Transport())
        finally:
            if old is not None:
                os.environ["OPENROUTER_API_KEY"] = old


class QuestionRequestCapTests(unittest.TestCase):
    """At most 3 API requests per interactive question, whatever mix of retries and JSON re-asks occurs."""

    def setUp(self):
        import json as _json
        self.json = _json
        self.sent = []

    def client(self, replies):
        from ragsource.llm import OpenRouterClient, RequestCap

        def inner(url, headers, body, timeout):
            self.sent.append(body)
            return replies.pop(0)

        self.cap = RequestCap(3, inner)
        return OpenRouterClient(api_key="k", model="m", max_retries=2, sleep=lambda s: None, transport=self.cap)

    def reply(self, content):
        body = self.json.dumps({"model": "m", "choices": [{"message": {"content": content}}],
                                "usage": {"prompt_tokens": 10, "completion_tokens": 2}}).encode()
        return 200, body, {}

    def ask(self, llm):
        from ragsource.answer import answer_question
        passages = [{"id": "D01-P1", "text": "p21 inhibits Cdk.", "source_url": "u"}]
        return answer_question("q?", lambda q: passages, llm, lambda t: len(t.split()), "words")

    def test_retries_and_the_json_reask_share_one_cap_of_three(self):
        from ragsource.llm import RequestCapExceeded
        llm = self.client([(429, b"x", {}), (429, b"x", {}), self.reply("not json"), self.reply('{"status":"answered","answer":"a","cited_ids":[]}')])
        with self.assertRaises(RequestCapExceeded):
            self.ask(llm)
        self.assertEqual(3, len(self.sent))  # the fourth request was never sent

    def test_a_clean_answer_uses_one_request_and_reset_gives_the_next_question_a_fresh_allowance(self):
        good = '{"status":"answered","answer":"a","cited_ids":["D01-P1"]}'
        llm = self.client([self.reply(good), self.reply(good)])
        self.assertTrue(self.ask(llm).verified)
        self.assertEqual(1, self.cap.count)
        self.cap.reset()
        self.assertTrue(self.ask(llm).verified)
        self.assertEqual(2, len(self.sent))

    def test_key_stages_of_a_question_are_logged_with_durations(self):
        llm = self.client([self.reply('{"status":"answered","answer":"a","cited_ids":["D01-P1"]}')])
        with self.assertLogs("ragsource.answer", level="INFO") as logged:
            self.ask(llm)
        text = "\n".join(logged.output)
        for expected in ("question received", "retrieval done", "in 0.", "evidence:", "query complete", "elapsed="):
            self.assertIn(expected, text)


if __name__ == "__main__":
    unittest.main()

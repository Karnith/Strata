"""serve/test_thinking_report.py - strata_thinking (the story-engine fork): the reply's thinking tokens, the budget the
server applied and how the thinking ended, on request.

    python -m pytest terminal/serve/test_thinking_report.py
"""
from __future__ import annotations

import json
import sys
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from serve import thinking_report  # noqa: E402
from serve.frontend import ChatTemplate  # noqa: E402
from serve.server import ByteTokenizer, MockEngine, Service, serve  # noqa: E402


class ThinkingEngine(MockEngine):
    """Thinks THOUGHT, closes it and answers; a prompt that already ends its thinking (the budget's wrap-up) gets the
    answer at once.  Records every prompt (as serve/test_server.py's ThinkingEngine)."""
    THOUGHT = "Let me think step by step about two plus two. " * 4          # 184 tokens, one per byte
    ANSWER = "The answer is 4."

    def __init__(self, tok):
        super().__init__(tok, "x", max_context=16384)
        self.prompts = []

    def generate(self, ids, max_new, sampling, cancel, embeddings=None):
        self.prompts.append(list(ids))
        done = self.tok.decode(ids).endswith("</think>\n\n")
        text = self.ANSWER if done else self.THOUGHT + "</think>\n\n" + self.ANSWER
        for t in (self.tok.encode(text) + self.tok.encode("<|im_end|>", parse_special=True))[:max_new]:
            if cancel.is_set():
                return
            yield t


class OverHttp(unittest.TestCase):
    def setUp(self):
        self.tok = ByteTokenizer()
        self.engine = ThinkingEngine(self.tok)
        self.svc = Service(self.engine, self.tok, ChatTemplate(Path(__file__).parent / "chat_template.jinja"))
        self.httpd = serve(self.svc, port=0)
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def chat(self, **extra):
        body = {"model": "m", "messages": [{"role": "user", "content": "2+2?"}], "max_tokens": 400,
                "strata_thinking": True, **extra}
        body = {k: v for k, v in body.items() if v is not None}
        req = urllib.request.Request(self.base + "/v1/chat/completions", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        try:
            response = urllib.request.urlopen(req, timeout=30)
        except urllib.error.HTTPError as error:
            response = error
        with response:
            data = response.read().decode()
            if "event-stream" in response.headers.get("Content-Type", ""):
                return response.status, [json.loads(line[6:]) for line in data.splitlines() if line.startswith("data: {")]
            return response.status, json.loads(data)

    def report(self, **extra):
        status, body = self.chat(**extra)
        self.assertEqual(status, 200, body)
        c = body["choices"][0]
        self.assertEqual(c["strata_thinking"]["tokens"], body["usage"]["completion_tokens_details"]["reasoning_tokens"])
        return c["strata_thinking"], body

    def test_without_the_field_the_choice_has_no_report(self):
        for value in (None, False):
            status, body = self.chat(strata_thinking=value, reasoning_budget_tokens=20)
            self.assertEqual(status, 200, body)
            self.assertNotIn("strata_thinking", body["choices"][0])
            self.assertEqual(body["choices"][0]["message"]["content"], ThinkingEngine.ANSWER)

    def test_the_model_closes_its_thinking(self):
        r, body = self.report()
        self.assertEqual(r["ended"], "model")
        self.assertIsNone(r["budget"])            # max_tokens 400: below the answer room's 1024, no budget
        self.assertGreaterEqual(r["tokens"], len(ThinkingEngine.THOUGHT))
        self.assertEqual(body["choices"][0]["message"]["reasoning_content"], ThinkingEngine.THOUGHT)
        self.assertEqual(len(self.engine.prompts), 1)

    def test_the_budget_closes_it(self):
        r, body = self.report(reasoning_budget_tokens=20)
        self.assertEqual((r["ended"], r["budget"]), ("budget", 20))
        self.assertGreater(r["tokens"], 20)        # the 20 and the wrap-up's sentence
        self.assertEqual(body["choices"][0]["message"]["content"], ThinkingEngine.ANSWER)
        self.assertEqual(len(self.engine.prompts), 2)
        # the same reply as without the field
        status, plain = self.chat(strata_thinking=None, reasoning_budget_tokens=20)
        self.assertEqual(plain["choices"][0]["message"], body["choices"][0]["message"])
        self.assertEqual(plain["usage"], body["usage"])

    def test_a_budget_the_reply_never_reaches(self):
        r, _ = self.report(reasoning_budget_tokens=300, max_tokens=1000)    # 500 kept for the answer: 300 stays
        self.assertEqual((r["ended"], r["budget"]), ("model", 300))
        r, _ = self.report(reasoning_budget_tokens=300)     # max_tokens 400 keeps 200 for the answer (#984): 200
        self.assertEqual((r["ended"], r["budget"]), ("model", 200))

    def test_the_budget_the_server_cut_down_is_the_one_reported(self):
        # max_tokens 600 keeps 300 for the answer (#984): a budget of 1000 becomes 300
        r, _ = self.report(reasoning_budget_tokens=1000, max_tokens=600)
        self.assertEqual((r["ended"], r["budget"]), ("model", 300))

    def test_the_answer_room_s_budget_is_reported(self):
        # no budget of its own and max_tokens from 1024 on: the server keeps 512 for the answer
        r, _ = self.report(max_tokens=1100)
        self.assertEqual((r["ended"], r["budget"]), ("model", 588))

    def test_a_reply_that_ends_inside_its_thinking(self):
        r, body = self.report(max_tokens=50)
        self.assertEqual((r["ended"], r["budget"]), ("unfinished", None))
        self.assertEqual(body["choices"][0]["finish_reason"], "length")

    def test_no_thinking(self):
        r, _ = self.report(chat_template_kwargs={"enable_thinking": False})
        self.assertEqual(r, {"tokens": 0, "budget": None, "ended": None})

    def test_streamed_the_report_rides_on_the_last_chunk(self):
        status, chunks = self.chat(stream=True, reasoning_budget_tokens=20)
        self.assertEqual(status, 200)
        with_report = [c for c in chunks if c.get("choices") and "strata_thinking" in c["choices"][0]]
        self.assertEqual(len(with_report), 1)
        self.assertEqual(with_report[0]["choices"][0]["strata_thinking"]["ended"], "budget")
        self.assertIsNotNone(with_report[0]["choices"][0]["finish_reason"])

    def test_a_bad_value_is_a_400_before_the_engine(self):
        for value in ("yes", 1, {"on": True}):
            status, body = self.chat(strata_thinking=value)
            self.assertEqual(status, 400, (value, body))
            self.assertIn("strata_thinking", json.dumps(body))
        self.assertEqual(self.engine.prompts, [])


class Parts(unittest.TestCase):
    def test_report(self):
        r = thinking_report.report
        self.assertEqual(r(0, None, 0, False), {"strata_thinking": {"tokens": 0, "budget": None, "ended": None}})
        self.assertEqual(r(12, None, 0, False)["strata_thinking"]["ended"], "model")
        self.assertEqual(r(715, 700, 1, False)["strata_thinking"], {"tokens": 715, "budget": 700, "ended": "budget"})
        # a wrap-up that found no room to answer: the reply ended inside the thinking
        self.assertEqual(r(700, 700, 1, True)["strata_thinking"]["ended"], "unfinished")

    def test_check_request(self):
        thinking_report.check_request({})
        thinking_report.check_request({"strata_thinking": False})
        with self.assertRaises(ValueError):
            thinking_report.check_request({"strata_thinking": "true"})
        self.assertTrue(thinking_report.asked({"strata_thinking": True}))
        self.assertFalse(thinking_report.asked({"strata_thinking": 1}))


if __name__ == "__main__":
    unittest.main()

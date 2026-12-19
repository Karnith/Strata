"""serve/test_error_text.py - strata_error_text (the story-engine fork): a structured answer's 502 carries the model's own
text for a client that asks, in fields of their own, and nowhere else.

    python -m pytest terminal/serve/test_error_text.py
"""
from __future__ import annotations

import json
import sys
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from serve import error_text  # noqa: E402
from serve.frontend import ChatTemplate  # noqa: E402
from serve.server import ByteTokenizer, MockEngine, Service, serve  # noqa: E402

FORMAT = {"type": "json_object"}
REFUSAL = "I cannot write this content."


class ErrorText(unittest.TestCase):
    def setUp(self):
        self.tok = ByteTokenizer()
        self.engine = MockEngine(self.tok, REFUSAL, max_context=16384)
        self.svc = Service(self.engine, self.tok, ChatTemplate(Path(__file__).parent / "chat_template.jinja"))
        self.svc.api_monitor = True                     # the monitor keeps records: the text must not reach them
        self.httpd = serve(self.svc, port=0)
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()

    def chat(self, script=None, **kwargs):
        if script is not None:
            self.engine = self.svc.engine = MockEngine(self.tok, script, max_context=16384)
        body = {"messages": [{"role": "user", "content": "Say who is there."}], "response_format": FORMAT,
                "reasoning_effort": "none", **kwargs}
        req = urllib.request.Request(self.base + "/v1/chat/completions", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        try:
            response = urllib.request.urlopen(req, timeout=10)
        except urllib.error.HTTPError as error:
            response = error
        with response:
            data = response.read().decode()
            if "event-stream" in response.headers.get("Content-Type", ""):
                errors = [json.loads(line[6:]) for line in data.splitlines() if line.startswith('data: {"error"')]
                return response.status, (errors[-1] if errors else {})
            return response.status, json.loads(data)

    def records(self):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and any(r.get("state") == "running" for r in self.svc.api_requests):
            time.sleep(0.02)
        return json.dumps(list(self.svc.api_requests), ensure_ascii=False)

    def test_without_the_field_the_502_is_as_before(self):
        for stream in (False, True):
            with self.subTest(stream=stream):
                code, reply = self.chat(stream=stream)
                if not stream:
                    self.assertEqual(code, 502)
                self.assertEqual(reply["error"]["code"], "structured_output_failed")
                self.assertNotIn("model_text", reply["error"])
                self.assertNotIn(REFUSAL, json.dumps(reply))

    def test_with_the_field_the_text_has_its_own_field(self):
        for stream in (False, True):
            with self.subTest(stream=stream):
                code, reply = self.chat(stream=stream, strata_error_text=True)
                if not stream:
                    self.assertEqual(code, 502)
                error = reply["error"]
                self.assertEqual(error["code"], "structured_output_failed")
                self.assertEqual(error["model_text"], REFUSAL)
                self.assertNotIn(REFUSAL, error["message"])
                self.assertNotIn("model_reasoning", error)      # (no reasoning: no field)
        records = self.records()
        self.assertIn("structured_output_failed", records)  # the monitor's records keep the error ...
        self.assertNotIn(REFUSAL, records)                   # ... without the text

    def test_the_reasoning_too(self):
        code, reply = self.chat("Thinking it over.</think>\n" + REFUSAL, reasoning_effort="low", strata_error_text=True)
        self.assertEqual(code, 502)
        self.assertEqual(reply["error"]["model_text"], REFUSAL)
        self.assertIn("Thinking it over.", reply["error"]["model_reasoning"])
        self.assertNotIn("Thinking it over.", self.records())

    def test_false_and_a_good_answer_change_nothing(self):
        code, reply = self.chat(strata_error_text=False)
        self.assertNotIn("model_text", reply["error"])
        code, reply = self.chat('{"who": "Ada"}', strata_error_text=True)
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(reply["choices"][0]["message"]["content"]), {"who": "Ada"})

    def test_a_bad_value_is_a_400(self):
        for bad in ("yes", 1, [True]):
            with self.subTest(bad=bad):
                code, reply = self.chat(strata_error_text=bad)
                self.assertEqual(code, 400)
                self.assertTrue(reply["error"]["message"].startswith("strata_error_text:"))

    def test_the_helpers(self):
        class E(Exception):
            pass
        e = E()
        self.assertEqual(error_text.fields(e, {"strata_error_text": True}), {})      # no text kept: nothing
        error_text.attach(e, {"content": "x", "reasoning_content": ""})
        self.assertEqual(error_text.fields(e, {"strata_error_text": True}), {"model_text": "x"})
        self.assertEqual(error_text.fields(e, {}), {})
        self.assertEqual(error_text.fields(e, None), {})


if __name__ == "__main__":
    unittest.main()

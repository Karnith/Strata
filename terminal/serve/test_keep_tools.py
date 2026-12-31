"""serve/test_keep_tools.py - strata_keep_tools (the story-engine fork): the tools stay in the prompt with tool_choice
"none", and the reply opens no call.

    python -m pytest terminal/serve/test_keep_tools.py
"""
from __future__ import annotations

import json
import sys
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from serve import constrained, keep_tools  # noqa: E402
from serve.frontend import ChatTemplate  # noqa: E402
from serve.server import IM_END, ByteTokenizer, LPLines, MockEngine, Service, serve  # noqa: E402

TOOLS = [{"type": "function", "function": {"name": "recall", "description": "Recall a memory.", "parameters": {
    "type": "object", "properties": {"about": {"type": "string"}}, "required": ["about"]}}}]
CALL = "<tool_call>\n<function=recall>\n<parameter=about>\nthe rope\n</parameter>\n</function>\n</tool_call>"
NOTE = {"type": "json_schema", "json_schema": {"name": "note", "strict": True, "schema": {
    "type": "object", "additionalProperties": False, "required": ["note"], "properties": {"note": {"type": "string"}}}}}


class Tokenizer(ByteTokenizer):
    SPECIALS = ByteTokenizer.SPECIALS + ["<tool_call>", "</tool_call>"]

    def token_bytes(self, token):
        return self.SPECIALS[token - 256].encode() if token >= 256 else bytes([token])


class ScriptEngine(MockEngine):
    """A model given as the replies it would write (each tokenized with its specials): at each step the next token of the
    first reply the tokens so far begin, the end of turn when it is whole.  `alts`: the logprobs where some text ends, as
    {text: [(piece, logprob)]}, a piece being one character, "<tool_call>" or "<END>"."""

    def __init__(self, tok, replies, alts=None):
        super().__init__(tok, replies[0], max_context=16384)
        self.end = tok.encode(IM_END, parse_special=True)[0]
        self.replies = [tok.encode(r, parse_special=True) for r in replies]
        self.alts, self.base, self.calls, self.prompts = alts or {}, None, [], []

    def _id(self, piece):
        return self.end if piece == "<END>" else self.tok.encode(piece, parse_special=True)[0]

    def generate(self, ids, max_new, sampling, cancel, embeddings=None):
        if self.base is None:
            self.base = len(ids)
        sampling = dict(sampling or {})
        self.calls.append((len(ids) - self.base, max_new, sampling))
        self.prompts.append(list(ids))
        self.lp_lines = LPLines(cancel)
        made = list(ids[self.base:])
        for _ in range(max_new):
            if cancel.is_set():
                return
            r = next((r for r in self.replies if r[:len(made)] == made), made)
            t = self.end if len(r) <= len(made) else r[len(made)]
            if sampling.get("logprobs"):
                alts = [(self._id(p), v) for p, v in self.alts.get(self.tok.decode(made), [])]
                head = dict(alts).get(t, -0.05)
                self.lp_lines.append((t, f"LP {head:.6f} " + " ".join(f"{i}:{v:.6f}" for i, v in alts) + "\n"))
            made.append(t)
            yield t
            if t == self.end:
                return


class OverHttp(unittest.TestCase):
    def start(self, replies, alts=None):
        self.tok = Tokenizer()
        self.engine = ScriptEngine(self.tok, replies, alts)
        self.svc = Service(self.engine, self.tok, ChatTemplate(Path(__file__).parent / "chat_template.jinja"))
        self.httpd = serve(self.svc, port=0)
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def chat(self, **kwargs):
        """Her mind's last round: the mind's tools, tool_choice "none" and the field (a None drops a field)."""
        body = {"messages": [{"role": "system", "content": "You are her mind."}, {"role": "user", "content": "Answer now."}],
                "tools": TOOLS, "tool_choice": "none", "strata_keep_tools": True, "reasoning_effort": "none",
                "temperature": 0, **kwargs}
        body = {k: v for k, v in body.items() if v is not None}
        req = urllib.request.Request(self.base + "/v1/chat/completions", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        try:
            response = urllib.request.urlopen(req, timeout=10)
        except urllib.error.HTTPError as error:
            response = error
        with response:
            data = response.read().decode()
            if "event-stream" in response.headers.get("Content-Type", ""):
                return response.status, [json.loads(line[6:]) for line in data.splitlines() if line.startswith("data: {")]
            return response.status, json.loads(data)

    def prompt_of(self, replies=("Fine.",), **kwargs):
        """The prompt the engine read for a request (a fresh server)."""
        self.start(list(replies))
        status, body = self.chat(**kwargs)
        self.assertEqual(status, 200, body)
        return self.engine.prompts[0], body

    def probes(self):
        return [c for c in self.engine.calls if c[2].get("top_logprobs") == constrained.PROBE_TOP]

    def test_the_prompt_is_the_one_with_the_tools_offered(self):
        kept, body = self.prompt_of()
        offered, _ = self.prompt_of(tool_choice=None, strata_keep_tools=None)
        self.assertEqual(kept, offered)
        self.assertIn("<tools>", self.tok.decode(kept))
        c = body["choices"][0]
        self.assertEqual((c["message"]["content"], c["finish_reason"]), ("Fine.", "stop"))
        self.assertNotIn("tool_calls", c["message"])
        self.assertEqual(c["strata_keep_tools"], {"replaced": 0})
        self.assertNotIn("strata_constrained", c)
        self.assertEqual(len(self.engine.calls), 1)

    def test_without_the_field_tool_choice_none_keeps_them_as_upstream_does(self):
        # since 0.2.47 (#8649 / #7546) upstream keeps the tools in the prompt for every tool_choice "none"; without the
        # field our guard does not run and the reply carries no strata_keep_tools
        offered, _ = self.prompt_of(tool_choice=None, strata_keep_tools=None)
        for value in (None, False):
            kept, body = self.prompt_of(strata_keep_tools=value)
            self.assertEqual(kept, offered)
            self.assertIn("<tools>", self.tok.decode(kept))
            self.assertNotIn("strata_keep_tools", body["choices"][0])

    def test_with_another_tool_choice_the_field_does_nothing(self):
        self.start([CALL])
        status, body = self.chat(tool_choice="auto")
        self.assertEqual(status, 200, body)
        c = body["choices"][0]
        self.assertEqual(c["message"]["tool_calls"][0]["function"]["name"], "recall")
        self.assertNotIn("strata_keep_tools", c)

    def test_a_call_after_some_text_is_refused_and_the_reply_goes_on(self):
        self.start(["Her answer." + CALL, "Her answer. Done."],
                   {"Her answer.": [("<tool_call>", -0.1), (" ", -0.9), ("<END>", -1.5)]})
        status, body = self.chat()
        self.assertEqual(status, 200, body)
        c = body["choices"][0]
        self.assertEqual((c["message"]["content"], c["finish_reason"]), ("Her answer. Done.", "stop"))
        self.assertNotIn("tool_calls", c["message"])
        self.assertEqual(c["strata_keep_tools"], {"replaced": 1})
        probes = self.probes()
        self.assertEqual(len(probes), 1)
        self.assertEqual((probes[0][1], probes[0][2]["temperature"]), (1, 0))     # one token, greedy
        _, clean = self.prompt_of(["Her answer. Done."])                           # the probe's token is not counted twice
        self.assertEqual(body["usage"]["completion_tokens"], clean["usage"]["completion_tokens"])

    def test_after_some_text_the_end_may_take_its_place(self):
        self.start(["Her answer." + CALL], {"Her answer.": [("<tool_call>", -0.1), ("<END>", -0.4), ("\n", -2.0)]})
        status, body = self.chat()
        self.assertEqual(status, 200, body)
        c = body["choices"][0]
        self.assertEqual((c["message"]["content"], c["finish_reason"]), ("Her answer.", "stop"))
        self.assertEqual(c["strata_keep_tools"], {"replaced": 1})

    def test_before_any_text_the_end_may_not(self):
        self.start([CALL, "Plain words."], {"": [("<tool_call>", -0.05), ("<END>", -0.3), ("P", -1.0)]})
        status, body = self.chat()
        self.assertEqual(status, 200, body)
        c = body["choices"][0]
        self.assertEqual((c["message"]["content"], c["finish_reason"]), ("Plain words.", "stop"))
        self.assertEqual(c["strata_keep_tools"], {"replaced": 1})

    def test_no_other_token_among_the_20_the_reply_ends(self):
        self.start([CALL], {"": [("<tool_call>", -0.05), ("<END>", -0.3)]})
        status, body = self.chat()
        self.assertEqual(status, 200, body)
        c = body["choices"][0]
        self.assertEqual(c["message"].get("content") or "", "")
        self.assertNotIn("tool_calls", c["message"])
        self.assertEqual(c["strata_keep_tools"], {"replaced": 1})

    def test_in_the_thinking_too(self):
        self.start(["Think." + CALL, "Think. More.\n</think>\n\nAnswer."], {"Think.": [("<tool_call>", -0.1), (" ", -0.5)]})
        status, body = self.chat(reasoning_effort="low")
        self.assertEqual(status, 200, body)
        c = body["choices"][0]
        self.assertEqual(c["message"]["content"], "Answer.")
        self.assertIn("Think. More.", c["message"].get("reasoning_content", ""))
        self.assertNotIn("tool_calls", c["message"])
        self.assertEqual(c["strata_keep_tools"], {"replaced": 1})

    def test_streamed_the_count_is_on_the_last_chunk(self):
        self.start(["Her answer." + CALL, "Her answer. Done."], {"Her answer.": [("<tool_call>", -0.1), (" ", -0.9)]})
        status, chunks = self.chat(stream=True)
        self.assertEqual(status, 200)
        marked = [c["choices"][0]["strata_keep_tools"] for c in chunks if c.get("choices") and "strata_keep_tools" in c["choices"][0]]
        self.assertEqual(marked, [{"replaced": 1}])
        self.assertEqual("".join(c["choices"][0]["delta"].get("content") or "" for c in chunks if c.get("choices")),
                         "Her answer. Done.")
        self.assertFalse(any(c["choices"][0]["delta"].get("tool_calls") for c in chunks if c.get("choices")))

    def test_with_strata_constrained_the_schema_still_holds_and_no_call_opens(self):
        head = '{"note": "a'
        self.start([head + '<tool_call>"}', head + 'b"}'], {head: [("<tool_call>", -0.1), ("b", -0.5)]})
        status, body = self.chat(response_format=NOTE, strata_constrained=True)
        self.assertEqual(status, 200, body)
        c = body["choices"][0]
        self.assertEqual(json.loads(c["message"]["content"]), {"note": "ab"})
        self.assertEqual(c["strata_keep_tools"], {"replaced": 1})
        self.assertEqual(c["strata_constrained"]["replaced"], 1)
        self.assertEqual(c["strata_constrained"]["replacements"][0]["path"], "note")
        prompt = self.tok.decode(self.engine.prompts[0])
        self.assertIn("<tools>", prompt)
        self.assertIn("OUTPUT FORMAT REQUIREMENT", prompt)
        self.assertNotIn("To use a tool", prompt)       # no call can be made: the directive does not speak of tools

    def test_a_bad_value_or_mcp_is_a_400(self):
        self.start(["Fine."])
        for kwargs in ({"strata_keep_tools": "yes"}, {"strata_keep_tools": 1}, {"strata_mcp": True}):
            status, body = self.chat(**kwargs)
            self.assertEqual(status, 400, body)
            self.assertIn("strata_keep_tools", json.dumps(body))
        self.assertEqual(self.engine.calls, [])


class Parts(unittest.TestCase):
    def test_shown(self):
        self.assertIs(keep_tools.shown({"tool_choice": "none", "strata_keep_tools": True}, TOOLS), TOOLS)
        self.assertIs(keep_tools.shown({"tool_choice": {"type": "none"}, "strata_keep_tools": True}, TOOLS), TOOLS)
        for req, tools in (({"tool_choice": "none"}, TOOLS), ({"tool_choice": "none", "strata_keep_tools": False}, TOOLS),
                           ({"tool_choice": "auto", "strata_keep_tools": True}, TOOLS),
                           ({"strata_keep_tools": True}, TOOLS), ({"tool_choice": "none", "strata_keep_tools": True}, None)):
            self.assertIsNone(keep_tools.shown(req, tools), req)
        with self.assertRaises(ValueError):
            keep_tools.shown({"strata_keep_tools": "true"}, None)

    def test_the_opening_must_be_one_token(self):
        self.assertEqual(keep_tools.opening_ids(Tokenizer()), {256 + Tokenizer.SPECIALS.index("<tool_call>")})
        with self.assertRaises(ValueError):
            keep_tools.opening_ids(ByteTokenizer())         # no such special: "<tool_call>" is eleven bytes

    def test_after_max_repairs_the_reply_ends_without_a_probe(self):
        tok = Tokenizer()
        banned = keep_tools.opening_ids(tok)
        nc = keep_tools.NoCalls(banned, tok, {tok.encode(IM_END, parse_special=True)[0]})
        nc.calls = keep_tools.MAX_REPAIRS

        class NoEngine:
            def generate(self, *a, **k):
                raise AssertionError("no probe after MAX_REPAIRS")
        self.assertFalse(nc.takes_in(next(iter(banned)), "content"))
        self.assertEqual(nc.fix(NoEngine(), [], {}, object(), slip=next(iter(banned))), ([], True))
        self.assertEqual((nc.calls, nc.replaced), (keep_tools.MAX_REPAIRS + 1, 1))


if __name__ == "__main__":
    unittest.main()

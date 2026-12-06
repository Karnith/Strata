"""serve/test_constrained.py - strata_constrained (the story-engine fork): the checker that holds a structured answer to its
schema while it is written, and the request's field.

    python -m pytest terminal/serve/test_constrained.py
"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from serve import constrained  # noqa: E402
from serve.constrained import Checker  # noqa: E402

DECISION = {"type": "object", "additionalProperties": False, "required": ["rope", "side", "moved"],
            "properties": {"rope": {"type": "boolean"}, "side": {"type": "string", "enum": ["port", "starboard"]},
                           "moved": {"type": "array", "maxItems": 2, "items": {
                               "type": "object", "additionalProperties": False, "required": ["about", "by"],
                               "properties": {"about": {"enum": ["crate", "barrel"]},
                                              "by": {"type": "integer", "minimum": 1, "maximum": 12}}}},
                           "note": {"type": "string"}}}
FORMAT = {"type": "json_schema", "json_schema": {"name": "decision", "schema": DECISION, "strict": True}}


def fits(schema, text, end=True) -> bool:
    """Every byte of `text` is allowed, and (end) the answer may stop there."""
    c = Checker(schema)
    return c.accept(text.encode()) and (c.can_end() if end else True)


class TheField(unittest.TestCase):
    def test_true_false_or_absent(self):
        for req in ({}, {"strata_constrained": None}, {"strata_constrained": False}, {"strata_constrained": True}):
            constrained.check_request(req)
        for bad in (1, "yes", [True]):
            with self.assertRaises(ValueError) as raised:
                constrained.check_request({"strata_constrained": bad})
            self.assertTrue(str(raised.exception).startswith("strata_constrained:"))

    def test_it_asks_only_with_a_json_schema_and_no_tools(self):
        self.assertEqual(constrained.ask({"strata_constrained": True, "response_format": FORMAT}).schema, DECISION)
        for req, tools in (({"response_format": FORMAT}, None), ({"strata_constrained": False, "response_format": FORMAT}, None),
                           ({"strata_constrained": True}, None),
                           ({"strata_constrained": True, "response_format": {"type": "json_object"}}, None),
                           ({"strata_constrained": True, "response_format": FORMAT}, [{"name": "x"}])):
            self.assertIsNone(constrained.ask(req, tools))

    def test_a_schema_it_cannot_hold_is_a_400(self):
        for schema in ({"anyOf": [{"type": "string"}]}, {"type": "object", "properties": {"a": {"$ref": "#/$defs/a"}}},
                       {"type": "array", "items": [{"type": "string"}]}, {"type": "object", "properties": {"a": False}},
                       {"type": "date"}):
            req = {"strata_constrained": True, "response_format": {"type": "json_schema", "json_schema": {"schema": schema}}}
            with self.assertRaises(ValueError) as raised:
                constrained.ask(req)
            self.assertIn("strata_constrained", str(raised.exception))
        self.assertIsNone(constrained.unsupported(DECISION))


class Objects(unittest.TestCase):
    def test_a_whole_answer(self):
        for text in ('{"rope": true, "side": "port", "moved": []}',
                     '{"moved":[{"by":3,"about":"barrel"}],"side":"starboard","rope":false,"note":"a \\"quoted\\" \\u00e9 word"}',
                     '\n  {\n  "rope" : false ,\n  "side" : "port",\n  "moved" : [ { "about" : "crate" , "by" : 12 } ]\n}\n'):
            self.assertTrue(fits(DECISION, text), text)

    def test_what_the_schema_forbids(self):
        for text in ('{"rope": "yes"', '{"rope": tru,', '{"side": "left"', '{"side": "Port"', '{"extra": 1',
                     '{"rope": true, "rope"', '{"rope": true,}', '{"rope": true}', '```json', 'Here', '{"moved": [{"about": "crate", "by": 0',
                     '{"moved": [{"about": "crate", "by": 13', '{"moved": [{"about": "crate", "by": 1.5',
                     '{"moved": [{"about": "crate", "by": 1}, {"about": "crate", "by": 1}, ', '{"note": "a\nb"',
                     '{"note": "\\x"', '{"rope": true, "side": "port", "moved": []} x', '{"rope":true "side"'):
            self.assertFalse(fits(DECISION, text, end=False), text)

    def test_it_cannot_end_early(self):
        for text in ('{"rope": true', '{"rope": true, "side": "port", "moved": [', '{"rope": true, "side": "port"}'[:-1]):
            c = Checker(DECISION)
            self.assertTrue(c.accept(text.encode()), text)
            self.assertFalse(c.can_end(), text)

    def test_a_rejected_token_leaves_it_as_it_was(self):
        c = Checker(DECISION)
        self.assertTrue(c.accept(b'{"ro'))
        self.assertFalse(c.accept(b'x"'))
        self.assertTrue(c.allows(b'pe"'))
        self.assertTrue(c.accept(b'pe": tr'))
        self.assertFalse(c.accept(b'ue,"rope'))       # each key once
        self.assertTrue(c.accept(b'ue, "side": "st'))

    def test_any_key_when_others_are_allowed(self):
        schema = {"type": "object", "required": ["a"], "properties": {"a": {"type": "integer"}}}
        self.assertTrue(fits(schema, '{"b": [1, {"c": null}], "a": -4, "d": "x"}'))
        self.assertFalse(fits(schema, '{"a": 1, "a": 2}', end=False))
        self.assertFalse(fits(schema, '{"b": 1}', end=False))          # a is required
        free = {"type": "object", "additionalProperties": {"type": "boolean"}}
        self.assertTrue(fits(free, '{"x": true, "y\\"z": false}'))
        self.assertFalse(fits(free, '{"x": 1', end=False))

    def test_blank_runs_are_bounded(self):
        c = Checker(DECISION)
        self.assertTrue(c.accept(b"{" + b"\n" * constrained.WS_RUN))
        self.assertFalse(c.accept(b"\n"))
        self.assertTrue(c.accept(b'"rope"'))


class Scalars(unittest.TestCase):
    def test_numbers(self):
        num = {"type": "number", "minimum": -1.5, "maximum": 2}
        for text, ok in (("0", True), ("-1.5", True), ("-1.25", True), ("2", True), ("2.0", True), ("1.999", True),
                         ("-1.6", False), ("2.01", False), ("3", False), ("-2", False), ("1e0", False), ("01", False), ("-", False)):
            self.assertEqual(fits(num, text), ok, text)
        self.assertTrue(fits({"type": "number"}, "-1.5e+3"))
        self.assertTrue(fits({"type": "integer"}, "-120"))
        self.assertFalse(fits({"type": "integer"}, "1.0"))
        self.assertTrue(fits({"type": "integer", "minimum": 10, "maximum": 199}, "15"))
        self.assertTrue(fits({"type": "integer", "minimum": 10, "maximum": 199}, "2", end=False))   # 20..199
        self.assertFalse(fits({"type": "integer", "minimum": 10, "maximum": 199}, "2"))
        self.assertFalse(fits({"type": "integer", "minimum": 10, "maximum": 19}, "2", end=False))
        self.assertFalse(fits({"type": "integer", "minimum": 1}, "-", end=False))     # ("-0" is 0)
        self.assertTrue(fits({"type": "number", "exclusiveMinimum": 0, "exclusiveMaximum": 1}, "0.5"))
        self.assertFalse(fits({"type": "number", "exclusiveMinimum": 0, "exclusiveMaximum": 1}, "1", end=False))
        self.assertFalse(fits({"type": "number", "exclusiveMinimum": 0}, "0"))

    def test_a_number_inside_an_array_ends_at_the_comma(self):
        arr = {"type": "array", "items": {"type": "integer", "maximum": 50}}
        self.assertTrue(fits(arr, "[1,20, 3 ,50]"))
        self.assertFalse(fits(arr, "[1, 51", end=False))
        self.assertFalse(fits(arr, "[1, 5 1", end=False))

    def test_enums_consts_and_null(self):
        self.assertTrue(fits({"enum": [1, 10, "x", None, True]}, "10"))
        self.assertTrue(fits({"type": "array", "items": {"enum": [1, 10]}}, "[1, 10,1]"))
        self.assertFalse(fits({"enum": [1, 10]}, "100", end=False))
        self.assertTrue(fits({"const": "fixed"}, '"fixed"'))
        self.assertFalse(fits({"const": "fixed"}, '"fixes', end=False))
        self.assertTrue(fits({"type": ["string", "null"]}, "null"))
        self.assertTrue(fits({"type": ["string", "null"]}, '"x"'))
        self.assertFalse(fits({"type": ["string", "null"]}, "1", end=False))
        self.assertTrue(fits({"type": "string", "enum": ["été", "x"]}, '"été"'))

    def test_a_root_number_ends_at_the_stop(self):
        c = Checker({"type": "integer"})
        self.assertTrue(c.accept(b"42"))
        self.assertFalse(c.done)
        self.assertTrue(c.can_end())


class Arrays(unittest.TestCase):
    def test_min_and_max_items(self):
        arr = {"type": "array", "minItems": 1, "maxItems": 2, "items": {"type": "boolean"}}
        self.assertTrue(fits(arr, "[true]"))
        self.assertTrue(fits(arr, "[true, false]"))
        self.assertFalse(fits(arr, "[]", end=False))
        self.assertFalse(fits(arr, "[true, false,", end=False))
        self.assertFalse(fits({"type": "array", "maxItems": 0}, "[1", end=False))
        self.assertTrue(fits({"type": "array", "maxItems": 0}, "[ ]"))


class Where(unittest.TestCase):
    def test_the_path_and_the_place(self):
        for text, want in (("", ("$", "value")), ('{', ("$", "between")), ('{"ro', ("$", "key")), ('{"rope"', ("$", "between")),
                           ('{"rope": ', ("rope", "value")), ('{"rope": tr', ("rope", "value")), ('{"rope": true', ("$", "between")),
                           ('{"moved": [', ("moved", "between")), ('{"moved": [{"about": "cr', ("moved[0].about", "value")),
                           ('{"moved": [{"about": "crate", "by": 1}, {"by": ', ("moved[1].by", "value")),
                           ('{"moved": [{"about": "crate", "by": 1}, ', ("moved", "between")),
                           ('{"rope": true, "side": "port", "moved": []}', ("$", "end"))):
            c = Checker(DECISION)
            self.assertTrue(c.accept(text.encode()), text)
            self.assertEqual(c.where(), want, text)

    def test_what_is_being_written(self):
        for text, want in (('{"ro', ("str", b"ro")), ('{"side": "sta', ("str", b"sta")), ('{"rope": tr', ("raw", b"tr")),
                           ('{"moved": [{"by": 1', ("raw", b"1")), ('{"note": "ab', ("str", b"")), ('{', ("raw", b""))):
            c = Checker(DECISION)
            self.assertTrue(c.accept(text.encode()), text)
            self.assertEqual(c.writing(), want, text)

    def test_heading(self):
        h = constrained.heading
        self.assertEqual(h("str", b"po", b'st", "moved"'), (b"post", True))
        self.assertEqual(h("str", b"", b'a\\"b" x'), (b'a\\"b', True))       # an escaped quote is not the end
        self.assertEqual(h("raw", b"", b' "yes", '), (b"yes", True))
        self.assertEqual(h("raw", b"tr", b"uthy}"), (b"truthy", True))
        self.assertEqual(h("raw", b"", b"maybe"), (b"maybe", False))
        self.assertEqual(len(h("str", b"", b"x" * 500)[0]), constrained.WANTED_MAX)


class Completion(unittest.TestCase):
    def test_it_writes_the_shortest_valid_end(self):
        for start in ('', '{', '{"rope": tr', '{"rope": true, "side": "star', '{"moved": [{"by": 1', '{"note": "half a sent',
                      '{"note": "esc \\', '{"note": "\\u00', '{"moved": [', '{"moved": [{"about": "crate", "by": 7}, '):
            c = Checker(DECISION)
            self.assertTrue(c.accept(start.encode()), start)
            tail = c.completion()
            self.assertIsNotNone(tail, start)
            self.assertTrue(c.done, start)
            whole = json.loads(start + tail.decode())
            self.assertEqual(set(DECISION["required"]) - set(whole), set(), start + tail.decode())
            self.assertTrue(fits(DECISION, start + tail.decode()), start + tail.decode())

    def test_bounds_and_lists(self):
        cases = ({"type": "integer", "minimum": 5, "maximum": 7}, {"type": "number", "exclusiveMinimum": 0, "exclusiveMaximum": 1},
                 {"type": "array", "minItems": 2, "items": {"enum": ["a", "b"]}}, {"type": "number", "minimum": 100},
                 {"type": "object", "required": ["k"], "properties": {"k": {"type": "number", "maximum": -3.5}}})
        for schema in cases:
            c = Checker(schema)
            tail = c.completion()
            self.assertIsNotNone(tail, schema)
            self.assertTrue(fits(schema, tail.decode()), (schema, tail))
        c = Checker({"type": "number", "exclusiveMinimum": 0.5, "maximum": 0.6})
        self.assertTrue(c.accept(b"0.5"))
        self.assertTrue(fits({"type": "number", "exclusiveMinimum": 0.5, "maximum": 0.6}, "0.5" + c.completion().decode()))

    def test_after_the_end_only_blanks(self):
        c = Checker({"type": "boolean"})
        self.assertTrue(c.accept(b"true"))
        self.assertEqual(c.completion(), b"")
        self.assertTrue(c.accept(b" \n"))
        self.assertFalse(c.accept(b"x"))


if __name__ == "__main__":
    unittest.main()


# ---- over HTTP: a scripted model that slips
import urllib.error  # noqa: E402
import urllib.request  # noqa: E402

from serve.frontend import ChatTemplate  # noqa: E402
from serve.server import IM_END, ByteTokenizer, LPLines, MockEngine, Service, serve  # noqa: E402

WHOLE = '{"rope": true, "side": "port", "moved": []}'


class Tokenizer(ByteTokenizer):
    def token_bytes(self, token):
        return self.SPECIALS[token - 256].encode() if token >= 256 else bytes([token])


class SlipEngine(MockEngine):
    """A model given as the answers it would write: at each step the next character of the first answer the text so far
    begins (the end of turn when it is whole).  `alts`: the logprobs where some text ends, as {text: [(char, logprob)]};
    the end of turn is "<END>"."""

    def __init__(self, tok, answers, alts=None):
        super().__init__(tok, answers[0], max_context=16384)
        self.answers, self.alts, self.base, self.calls = answers, alts or {}, None, []
        self.end = tok.encode(IM_END, parse_special=True)[0]

    def _id(self, ch):
        return self.end if ch == "<END>" else ch.encode()[0]

    def generate(self, ids, max_new, sampling, cancel, embeddings=None):
        if self.base is None:
            self.base = len(ids)
        sampling = dict(sampling or {})
        self.calls.append((len(ids) - self.base, max_new, sampling))
        self.lp_lines = LPLines(cancel)
        made = list(ids[self.base:])
        for _ in range(max_new):
            if cancel.is_set():
                return
            text = self.tok.decode(made)
            a = next((a for a in self.answers if a.startswith(text)), text)
            t = self.end if a == text else a[len(text)].encode()[0]
            if sampling.get("logprobs"):
                alts = [(self._id(c), v) for c, v in self.alts.get(text, [])]
                head = dict(alts).get(t, -0.05)
                self.lp_lines.append((t, f"LP {head:.6f} " + " ".join(f"{i}:{v:.6f}" for i, v in alts) + "\n"))
            made.append(t)
            yield t
            if t == self.end:
                return


class OverHttp(unittest.TestCase):
    def start(self, answers, alts=None):
        self.tok = Tokenizer()
        self.engine = SlipEngine(self.tok, answers, alts)
        self.svc = Service(self.engine, self.tok, ChatTemplate(Path(__file__).parent / "chat_template.jinja"))
        self.httpd = serve(self.svc, port=0)
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def chat(self, **kwargs):
        body = {"messages": [{"role": "user", "content": "Decide."}], "response_format": FORMAT, "reasoning_effort": "none",
                "temperature": 0, **kwargs}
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

    def probes(self):
        return [c for c in self.engine.calls if c[2].get("top_logprobs") == constrained.PROBE_TOP]

    def replaced(self, c, *entries):
        """The choice's strata_constrained, with these replacements (path, at, logprob, wanted)."""
        self.assertEqual(c["strata_constrained"]["replacements"],
                         [{"path": p, "at": a, "logprob": lp, "wanted": w} for p, a, lp, w in entries])

    def test_a_slip_takes_the_most_likely_allowed_token(self):
        self.start(['{"rope": "yes", "side": "port", "moved": []}', WHOLE],
                   {'{"rope": ': [('"', -0.2), ("t", -1.2), ("f", -2.3)]})
        status, body = self.chat(strata_constrained=True)
        self.assertEqual(status, 200, body)
        c = body["choices"][0]
        self.assertEqual(json.loads(c["message"]["content"]), json.loads(WHOLE))
        self.assertEqual((c["strata_constrained"]["replaced"], c["strata_constrained"]["completed"]), (1, False))
        self.replaced(c, ("rope", "value", -1.2, "yes"))
        self.assertEqual(c["finish_reason"], "stop")
        probes = self.probes()
        self.assertEqual(len(probes), 1)
        self.assertEqual((probes[0][1], probes[0][2]["temperature"]), (constrained.PEEK, 0))   # greedy, reading on
        self.assertNotIn("logprobs", c)

    def test_an_enum_value_cut_in_the_middle(self):
        self.start(['{"rope": true, "side": "post", "moved": []}', WHOLE], {'{"rope": true, "side": "po': [("s", -0.1), ("r", -2.0)]})
        status, body = self.chat(strata_constrained=True)
        self.assertEqual(status, 200, body)
        c = body["choices"][0]
        self.assertEqual(json.loads(c["message"]["content"])["side"], "port")
        self.replaced(c, ("side", "value", -2.0, "post"))            # (the "po" it had written, and the rest)

    def test_a_key_the_schema_does_not_have(self):
        self.start(['{"error": 1}', WHOLE], {'{"': [("e", -0.1), ("r", -1.0)]})
        status, body = self.chat(strata_constrained=True)
        self.assertEqual(status, 200, body)
        self.replaced(body["choices"][0], ("$", "key", -1.0, "error"))

    def test_an_item_of_a_list(self):
        head = '{"rope": true, "side": "port", "moved": [{"about": "crate", "by": 2}, {"about": "'
        self.start([head + 'ellis_ribs", "by": 3}]}', head + 'barrel", "by": 3}]}'], {head: [("ell", -0.1), ("b", -3.5)]})
        status, body = self.chat(strata_constrained=True)
        self.assertEqual(status, 200, body)
        c = body["choices"][0]
        self.assertEqual(json.loads(c["message"]["content"])["moved"][1], {"about": "barrel", "by": 3})
        self.replaced(c, ("moved[1].about", "value", -3.5, "ellis_ribs"))

    def test_an_early_end_is_not_taken(self):
        self.start(['{"rope": true}', WHOLE], {'{"rope": true': [("}", -0.1), (",", -1.0), ("<END>", -3.0)]})
        status, body = self.chat(strata_constrained=True)
        self.assertEqual(status, 200, body)
        self.assertEqual(json.loads(body["choices"][0]["message"]["content"]), json.loads(WHOLE))
        self.assertEqual(body["choices"][0]["strata_constrained"]["replaced"], 1)
        self.replaced(body["choices"][0], ("$", "between", -1.0, "}"))

    def test_none_allowed_the_server_completes_it(self):
        self.start(['{"rope": maybe}'], {'{"rope": ': [("m", -0.1), ('"', -0.5)]})
        status, body = self.chat(strata_constrained=True)
        self.assertEqual(status, 200, body)
        c = body["choices"][0]
        self.assertEqual(json.loads(c["message"]["content"]), {"rope": False, "side": "port", "moved": []})
        self.assertEqual((c["strata_constrained"]["replaced"], c["strata_constrained"]["completed"]), (1, True))
        self.replaced(c, ("rope", "value", None, "maybe"))
        self.assertEqual(c["finish_reason"], "stop")

    def test_text_after_the_whole_answer_ends_it(self):
        self.start([WHOLE + "\n\nDone."])
        status, body = self.chat(strata_constrained=True)
        self.assertEqual(status, 200, body)
        self.assertEqual(json.loads(body["choices"][0]["message"]["content"]), json.loads(WHOLE))
        self.assertEqual(body["choices"][0]["strata_constrained"]["replaced"], 1)
        self.replaced(body["choices"][0], ("$", "end", None, "D"))
        self.assertEqual(self.probes(), [])                     # no read needed: the answer was whole

    def test_a_clean_answer_reports_zero(self):
        self.start([WHOLE])
        status, body = self.chat(strata_constrained=True)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["choices"][0]["strata_constrained"], {"replaced": 0, "completed": False, "replacements": []})
        self.assertEqual(len(self.engine.calls), 1)

    def test_streamed_the_count_is_on_the_last_chunk(self):
        self.start(['{"rope": "yes", "side": "port", "moved": []}', WHOLE], {'{"rope": ': [('"', -0.2), ("t", -1.2)]})
        status, chunks = self.chat(strata_constrained=True, stream=True)
        self.assertEqual(status, 200)
        marked = [c["choices"][0]["strata_constrained"] for c in chunks if c.get("choices") and "strata_constrained" in c["choices"][0]]
        self.assertEqual(marked, [{"replaced": 1, "completed": False,
                                   "replacements": [{"path": "rope", "at": "value", "logprob": -1.2, "wanted": "yes"}]}])
        self.assertEqual(json.loads("".join(c["choices"][0]["delta"].get("content") or "" for c in chunks if c.get("choices"))),
                         json.loads(WHOLE))

    def test_sampled_it_draws_among_the_allowed(self):
        self.start(['{"rope": "yes", "side": "port", "moved": []}', WHOLE, '{"rope": false, "side": "port", "moved": []}'],
                   {'{"rope": ': [('"', -0.1), ("t", -1.0), ("f", -1.1), ("x", -0.5)]})
        status, body = self.chat(strata_constrained=True, temperature=1.0, seed=7)
        self.assertEqual(status, 200, body)
        self.assertIn(json.loads(body["choices"][0]["message"]["content"])["rope"], (True, False))

    def test_with_value_probs_the_entries_still_spell_the_answer(self):
        self.start(['{"rope": "yes", "side": "port", "moved": []}', WHOLE], {'{"rope": ': [('"', -0.2), ("t", -1.2), ("f", -2.3)]})
        status, body = self.chat(strata_constrained=True, strata_value_probs=True)
        self.assertEqual(status, 200, body)
        vp = body["choices"][0]["strata_value_probs"]
        self.assertEqual(vp["rope"]["value"], True)
        self.assertEqual((vp["rope"]["token"], vp["rope"]["logprob"]), ("t", -1.2))   # the picked token's own logprob
        self.assertEqual(vp["side"]["value"], "port")

    def test_without_the_field_nothing_changes(self):
        self.start([WHOLE + "\n\nDone."])
        status, body = self.chat()
        self.assertEqual(status, 200, body)
        self.assertNotIn("strata_constrained", body["choices"][0])
        self.assertEqual(json.loads(body["choices"][0]["message"]["content"]), json.loads(WHOLE))
        self.assertEqual(len(self.engine.calls), 1)

    def test_an_unsupported_schema_or_value_is_a_400(self):
        self.start([WHOLE])
        fmt = {"type": "json_schema", "json_schema": {"name": "x", "schema": {"anyOf": [DECISION]}}}
        for kwargs in ({"strata_constrained": True, "response_format": fmt}, {"strata_constrained": "yes"}):
            status, body = self.chat(**kwargs)
            self.assertEqual(status, 400, body)
            self.assertIn("strata_constrained", json.dumps(body))

    def test_the_thinking_is_not_held_to_it(self):
        think = "Rope? {not json} maybe.\n</think>\n\n"
        self.start([think + '{"rope": "yes", "side": "port", "moved": []}', think + WHOLE],
                   {think + '{"rope": ': [('"', -0.2), ("t", -1.2)]})
        status, body = self.chat(strata_constrained=True, reasoning_effort="low")
        self.assertEqual(status, 200, body)
        c = body["choices"][0]
        self.assertEqual(json.loads(c["message"]["content"]), json.loads(WHOLE))
        self.assertIn("{not json}", c["message"].get("reasoning_content", ""))
        self.replaced(c, ("rope", "value", -1.2, "yes"))

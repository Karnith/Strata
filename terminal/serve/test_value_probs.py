"""serve/test_value_probs.py - strata_value_probs (the story-engine fork): the logprobs where each enum or boolean value of a
structured answer starts, SemIf's reading inside one structured call.

    python -m pytest terminal/serve/test_value_probs.py
"""
from __future__ import annotations

import json
import math
import sys
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from serve import q4_logprobs, value_probs  # noqa: E402
from serve.frontend import ChatTemplate  # noqa: E402
from serve.server import ByteTokenizer, LPLines, MockEngine, Service, serve  # noqa: E402

SCHEMA = {"type": "object", "additionalProperties": False, "required": ["q1", "ok", "note"],
          "properties": {"q1": {"type": "string", "enum": ["A", "B", "C"]}, "ok": {"type": "boolean"}, "note": {"type": "string"}}}
FORMAT = {"type": "json_schema", "json_schema": {"name": "check", "schema": SCHEMA}}
ANSWER = '{"q1": "B", "ok": true, "note": "fine"}'


def entries(tokens, alts=None):
    """logprobs.content entries for these token texts: token i has logprob -(i + 1) / 10 and its alternatives."""
    return [{"token": t, "logprob": -(i + 1) / 10, "bytes": list(t.encode()),
             "top_logprobs": (alts or {}).get(i, [{"token": t, "logprob": -(i + 1) / 10}])} for i, t in enumerate(tokens)]


def choice(tokens, alts=None):
    return {"message": {"role": "assistant", "content": "".join(tokens)}, "logprobs": {"content": entries(tokens, alts)}}


class TheField(unittest.TestCase):
    def test_true_false_or_absent(self):
        for req in ({}, {"strata_value_probs": None}, {"strata_value_probs": True}, {"strata_value_probs": False}):
            value_probs.check_request(req)
        for bad in (1, "yes", [True], {"a": 1}):
            with self.assertRaises(ValueError) as raised:
                value_probs.check_request({"strata_value_probs": bad})
            self.assertTrue(str(raised.exception).startswith("strata_value_probs:"))

    def test_it_asks_for_logprobs_only_with_a_json_schema(self):
        for req in ({"response_format": FORMAT}, {"strata_value_probs": False, "response_format": FORMAT},
                    {"strata_value_probs": True}, {"strata_value_probs": True, "response_format": {"type": "json_object"}}):
            before = dict(req)
            self.assertIsNone(value_probs.ask(req))
            self.assertEqual(req, before)                       # untouched
        req = {"strata_value_probs": True, "response_format": FORMAT}
        got = value_probs.ask(req)
        self.assertEqual((got.schema, got.strip), (SCHEMA, True))
        self.assertEqual((req["logprobs"], req["top_logprobs"]), (True, value_probs.TOP))

    def test_a_request_that_asked_for_logprobs_keeps_them(self):
        req = {"strata_value_probs": True, "response_format": FORMAT, "logprobs": True, "top_logprobs": 5}
        got = value_probs.ask(req)
        self.assertFalse(got.strip)
        self.assertEqual(req["top_logprobs"], 5)
        req = {"strata_value_probs": True, "response_format": FORMAT, "logprobs": True}
        self.assertFalse(value_probs.ask(req).strip)
        self.assertEqual(req["top_logprobs"], value_probs.TOP)  # (none named: the alternatives are needed)

    def test_the_engine_rule(self):
        """Value probabilities in a batch slot need the engine to write LP lines on its BT lines (INFO bt_logprobs=1), on any engine."""
        self.assertTrue(q4_logprobs.bt_takes(SimpleNamespace(info={"bt_logprobs": "1"})))
        for info in ({"logprobs": "1"}, {"bt_logprobs": "0"}, {}, None):
            self.assertFalse(q4_logprobs.bt_takes(SimpleNamespace(info=info)))
        self.assertFalse(q4_logprobs.bt_takes(object()))


class Compute(unittest.TestCase):
    def test_the_token_where_each_value_starts(self):
        tokens = ['{"', 'q1', '":', ' "', 'B', '",', ' "', 'ok', '":', ' true', ',', ' "', 'note', '":', ' "', 'fine', '"}']
        alts = {4: [{"token": "B", "logprob": -0.1}, {"token": "A", "logprob": -2.5}],
                9: [{"token": " true", "logprob": -1.0}, {"token": " false", "logprob": -0.5}]}
        got = value_probs.compute(choice(tokens, alts), SCHEMA)
        self.assertEqual(set(got), {"q1", "ok"})                 # the free-text note is not a choice
        allowed = {k: got[k].pop("allowed_top_logprobs") for k in got}
        self.assertEqual(got["q1"], {"value": "B", "token": "B", "logprob": -0.5, "top_logprobs": alts[4]})
        self.assertEqual(got["ok"], {"value": True, "token": " true", "logprob": -1.0, "top_logprobs": alts[9]})
        self.assertEqual([a["token"] for a in allowed["q1"]], ["B", "A"])
        self.assertAlmostEqual(sum(math.exp(a["logprob"]) for a in allowed["q1"]), 1.0)
        self.assertAlmostEqual(allowed["q1"][0]["logprob"] - allowed["q1"][1]["logprob"], 2.4)   # (the ratio kept)

    def test_the_allowed_are_those_the_schema_takes_there(self):
        tokens = ['{"q1": ', '"', 'B', '", "ok":', ' true', ', "note": ""}']
        alts = {2: [{"token": "B", "logprob": -0.2}, {"token": "Z", "logprob": -0.5}, {"token": "A", "logprob": -2.0},
                    {"token": '"', "logprob": -3.0}],
                4: [{"token": " true", "logprob": -0.1}, {"token": ' "yes', "logprob": -0.4}, {"token": " f", "logprob": -2.0},
                    {"token": " null", "logprob": -2.5}, {"token": " ", "logprob": -3.0}]}
        got = value_probs.compute(choice(tokens, alts), SCHEMA)
        self.assertEqual([a["token"] for a in got["q1"]["allowed_top_logprobs"]], ["B", "A"])   # Z is no option; "" neither
        self.assertEqual([a["token"] for a in got["ok"]["allowed_top_logprobs"]], [" true", " f", " "])
        self.assertAlmostEqual(sum(math.exp(a["logprob"]) for a in got["ok"]["allowed_top_logprobs"]), 1.0)
        self.assertEqual(got["ok"]["allowed_top_logprobs"][0]["bytes"], list(b" true"))

    def test_no_allowed_lists_for_a_schema_the_check_does_not_hold(self):
        schema = {"type": "object", "properties": {"q1": {"$ref": "#/$defs/q"}, "ok": {"type": "boolean"}}, "$defs": {"q": {"enum": ["A", "B"]}}}
        got = value_probs.compute(choice(list('{"q1": "B", "ok": true}')), schema)
        self.assertEqual(set(got), {"q1", "ok"})
        self.assertFalse(any("allowed_top_logprobs" in v for v in got.values()))

    def test_a_token_that_holds_the_quote_and_the_first_letter(self):
        tokens = ['{"q1":', ' "B', '", "ok": ', 'false', ', "note": "x"}']
        got = value_probs.compute(choice(tokens), SCHEMA)
        self.assertEqual((got["q1"]["token"], got["q1"]["value"]), (' "B', "B"))
        self.assertEqual((got["ok"]["token"], got["ok"]["value"]), ("false", False))

    def test_fenced_json_and_text_before_it(self):
        tokens = ["Here:\n```json\n", '{"q1": "', 'C', '", "ok": false, "note": ""}', "\n```"]
        got = value_probs.compute(choice(tokens), SCHEMA)
        self.assertEqual((got["q1"]["token"], got["q1"]["value"]), ("C", "C"))

    def test_nested_refs_any_of_const_and_arrays(self):
        schema = {"type": "object", "$defs": {"kind": {"enum": ["slip", "fine"]}},
                  "properties": {"slips": {"type": "array", "items": {"type": "object", "properties": {
                      "kind": {"$ref": "#/$defs/kind"}, "sure": {"anyOf": [{"type": "boolean"}, {"type": "null"}]},
                      "n": {"enum": [1, 2, 3]}, "tag": {"const": "x"}, "why": {"type": "string"}}}},
                      "pair": {"type": "array", "prefixItems": [{"type": "boolean"}, {"type": "string"}]}}}
        text = '{"slips": [{"kind": "slip", "sure": false, "n": 2, "tag": "x", "why": "y"}, {"kind": "fine", "sure": null, "n": 1}], "pair": [true, "z"]}'
        got = value_probs.compute(choice(list(text)), schema)
        self.assertEqual(sorted(got), ["pair[0]", "slips[0].kind", "slips[0].n", "slips[0].sure", "slips[0].tag", "slips[1].kind", "slips[1].n"])
        self.assertEqual((got["slips[0].kind"]["token"], got["slips[1].kind"]["value"], got["slips[0].n"]["value"]), ("s", "fine", 2))
        self.assertEqual(got["slips[0].kind"]["logprob"], -(text.index('"slip"') + 2) / 10)   # the character after the quote

    def test_values_that_are_not_choices(self):
        schema = {"type": "object", "properties": {"q1": {"enum": ["A", "B"]}, "n": {"enum": [1, 2]}, "e": {"enum": ["", "x"]}}}
        got = value_probs.compute(choice(list('{"q1": "Z", "n": true, "e": ""}')), schema)
        self.assertEqual(got, {})                                # not in its enum, a boolean against numbers, an empty string

    def test_tokens_that_do_not_spell_the_text(self):
        c = choice(list(ANSWER))
        c["message"]["content"] = ANSWER + " "
        self.assertEqual(value_probs.compute(c, SCHEMA), {})
        self.assertEqual(value_probs.compute({"message": {"content": ANSWER}}, SCHEMA), {})
        self.assertEqual(value_probs.compute(choice(list('{"q1": "B", "ok": tru')), SCHEMA), {})   # cut off: not JSON


class Tokenizer(ByteTokenizer):
    def token_bytes(self, token):
        return self.SPECIALS[token - 256].encode() if token >= 256 else bytes([token])


class LpEngine(MockEngine):
    """MockEngine with the LP line of each token (token i: logprob -(i + 1) / 100, two alternatives)."""

    def generate(self, ids, max_new, sampling, cancel, embeddings=None):
        self.sampling, self.lp_lines = dict(sampling or {}), LPLines(cancel)
        for i, t in enumerate(super().generate(ids, max_new, sampling, cancel, embeddings)):
            self.lp_lines.append((t, f"LP {-(i + 1) / 100:.6f} 65:-0.500000 66:-1.250000\n"))
            yield t


class OverHttp(unittest.TestCase):
    def setUp(self):
        self.tok = Tokenizer()
        self.engine = LpEngine(self.tok, ANSWER, max_context=16384)
        self.svc = Service(self.engine, self.tok, ChatTemplate(Path(__file__).parent / "chat_template.jinja"))
        self.httpd = serve(self.svc, port=0)
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()

    def chat(self, **kwargs):
        body = {"messages": [{"role": "user", "content": "Check it."}], "response_format": FORMAT, "reasoning_effort": "none", **kwargs}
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

    def test_the_answer_carries_them_and_no_logprobs(self):
        status, body = self.chat(strata_value_probs=True)
        self.assertEqual(status, 200, body)
        c = body["choices"][0]
        self.assertEqual(json.loads(c["message"]["content"]), json.loads(ANSWER))
        self.assertNotIn("logprobs", c)
        vp = c["strata_value_probs"]
        self.assertEqual(set(vp), {"q1", "ok"})
        self.assertEqual((vp["q1"]["value"], vp["q1"]["token"], vp["q1"]["logprob"]), ("B", "B", -(ANSWER.index("B") + 1) / 100))
        self.assertEqual([a["token"] for a in vp["q1"]["top_logprobs"]], ["A", "B"])
        self.assertEqual((vp["ok"]["value"], vp["ok"]["token"]), (True, "t"))
        self.assertEqual(self.engine.sampling.get("top_logprobs"), value_probs.TOP)

    def test_with_logprobs_asked_both_come(self):
        status, body = self.chat(strata_value_probs=True, logprobs=True, top_logprobs=2)
        self.assertEqual(status, 200, body)
        c = body["choices"][0]
        self.assertEqual("".join(e["token"] for e in c["logprobs"]["content"]), c["message"]["content"])
        self.assertEqual(c["strata_value_probs"]["q1"]["value"], "B")

    def test_streamed_on_the_content_piece(self):
        status, chunks = self.chat(strata_value_probs=True, stream=True)
        self.assertEqual(status, 200)
        pieces = [c["choices"][0] for c in chunks if c.get("choices")]
        self.assertEqual([p["strata_value_probs"]["q1"]["value"] for p in pieces if "strata_value_probs" in p], ["B"])
        self.assertFalse(any("logprobs" in p for p in pieces))

    def test_without_the_field_nothing_changes(self):
        status, body = self.chat()
        self.assertEqual(status, 200)
        self.assertNotIn("strata_value_probs", body["choices"][0])
        self.assertNotIn("logprobs", body["choices"][0])
        self.assertIsNone(self.engine.sampling.get("logprobs"))

    def test_a_bad_value_is_a_400(self):
        status, body = self.chat(strata_value_probs="yes")
        self.assertEqual(status, 400)
        self.assertIn("strata_value_probs", json.dumps(body))


if __name__ == "__main__":
    unittest.main()

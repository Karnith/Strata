"""serve/test_q4_logprobs.py - logprobs on Qwen4 (the story-engine fork): logprobs= / allowed= go to a strata-q4-lite whose
INFO line says logprobs=1, and the request is no longer refused there; the published engine is refused as before.

    python -m pytest terminal/serve/test_q4_logprobs.py
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from serve import q4_logprobs, qwen4_kind  # noqa: E402
from serve.server import StrataEngine, refuse_for_split  # noqa: E402


class Engine:
    def __init__(self, q4s=True, info=None):
        self.q4s_engine = q4s
        self.info = info or {}


FORK = Engine(info={"logprobs": "1"})
PUBLISHED = Engine()


class TheEngineSaysSo(unittest.TestCase):
    def test_a_q4_engine_with_logprobs_in_info(self):
        self.assertTrue(q4_logprobs.engine_takes(FORK))

    def test_missing_or_other_is_no(self):
        for info in ({}, {"logprobs": "0"}, {"logprobs": None}, {"logprobs": "yes"}):
            self.assertFalse(q4_logprobs.engine_takes(Engine(info=info)), info)

    def test_another_engine_never(self):
        self.assertFalse(q4_logprobs.engine_takes(Engine(q4s=False, info={"logprobs": "1"})))
        self.assertFalse(q4_logprobs.engine_takes(object()))


class TheKeys(unittest.TestCase):
    def test_top_logprobs(self):
        self.assertEqual(q4_logprobs.keys({"logprobs": True, "top_logprobs": 5}), " logprobs=5")
        self.assertEqual(q4_logprobs.keys({"logprobs": True}), " logprobs=0")
        self.assertEqual(q4_logprobs.keys({"logprobs": True, "top_logprobs": 99}), " logprobs=20")

    def test_allowed_ids(self):
        self.assertEqual(q4_logprobs.keys({"logprobs": True, "allowed_token_ids": [9454, 2753]}), " logprobs=0 allowed=9454,2753")

    def test_nothing_asked_nothing_sent(self):
        for sampling in ({}, {"logprobs": False}, {"logprobs": None}, {"allowed_token_ids": [1, 2]}):
            self.assertEqual(q4_logprobs.keys(sampling), "", sampling)


class Refused(unittest.TestCase):
    LP = {"logprobs": True, "top_logprobs": 3}

    def test_the_published_engine_still_refuses(self):
        with self.assertRaises(ValueError) as e:
            q4_logprobs.refuse(PUBLISHED, dict(self.LP))
        self.assertEqual(str(e.exception), qwen4_kind.REFUSED["logprobs"])

    def test_the_fork_engine_takes_logprobs(self):
        q4_logprobs.refuse(FORK, dict(self.LP))
        refuse_for_split(FORK, dict(self.LP))

    def test_logit_bias_is_refused_by_both(self):
        for engine in (PUBLISHED, FORK):
            with self.assertRaises(ValueError) as e:
                q4_logprobs.refuse(engine, {"logit_bias": {"5": -100}})
            self.assertEqual(str(e.exception), qwen4_kind.REFUSED["logit_bias"])

    def test_another_engine_is_not_this_files_business(self):
        q4_logprobs.refuse(Engine(q4s=False), dict(self.LP))


class SamplingKeys(unittest.TestCase):
    SAMPLING = {"temperature": 0.7, "logprobs": True, "top_logprobs": 3}

    def test_the_published_engine_gets_what_it_got(self):
        keys = StrataEngine.sampling_keys(dict(self.SAMPLING), q4s=True)
        self.assertNotIn("logprobs=", keys)
        self.assertEqual(keys, StrataEngine.sampling_keys({"temperature": 0.7}, q4s=True))

    def test_an_engine_with_lp_lines_gets_the_keys(self):
        keys = StrataEngine.sampling_keys(dict(self.SAMPLING), q4s=True, q4_lp=True)
        self.assertTrue(keys.endswith(" logprobs=3"), keys)
        self.assertIn("temperature=0.7", keys)

    def test_with_checkpoints_too(self):
        keys = StrataEngine.sampling_keys({**self.SAMPLING, "strata_checkpoint": False}, q4s=True, q4_ckpt=True, q4_lp=True)
        self.assertTrue(keys.endswith(" ckpt=0 logprobs=3"), keys)


if __name__ == "__main__":
    unittest.main()

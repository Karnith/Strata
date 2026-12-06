"""serve/test_slot_ckpt.py - slot checkpoints on Qwen4 (the story-engine fork): pin= and ckpt=0 go to a strata-q4-lite whose
INFO line says slot_ckpt=N, and to no other engine.

    python -m pytest terminal/serve/test_slot_ckpt.py
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from serve import slot_ckpt  # noqa: E402
from serve.server import StrataEngine  # noqa: E402


class Engine:
    def __init__(self, q4s=True, info=None):
        self.q4s_engine = q4s
        self.info = info or {}


class TheEngineSaysSo(unittest.TestCase):
    def test_a_q4_engine_with_slot_ckpt_in_info(self):
        self.assertTrue(slot_ckpt.engine_takes(Engine(info={"slot_ckpt": "3"})))

    def test_slot_ckpt_zero_or_missing_or_odd_is_no(self):
        for info in ({"slot_ckpt": "0"}, {}, {"slot_ckpt": "x"}, {"slot_ckpt": None}):
            self.assertFalse(slot_ckpt.engine_takes(Engine(info=info)), info)

    def test_another_engine_never(self):
        self.assertFalse(slot_ckpt.engine_takes(Engine(q4s=False, info={"slot_ckpt": "3"})))
        self.assertFalse(slot_ckpt.engine_takes(Engine(q4s=False, info={"prefix_cache": "8192"})))
        self.assertFalse(slot_ckpt.engine_takes(object()))

    def test_the_prefix_cache_takes_them_too(self):
        """Q4-PCACHE: an engine with the shared cache (and no per-slot checkpoints) gets pin= and ckpt=0 as well."""
        self.assertTrue(slot_ckpt.engine_takes(Engine(info={"prefix_cache": "8192"})))
        self.assertTrue(slot_ckpt.engine_takes(Engine(info={"slot_ckpt": "x", "prefix_cache": "64"})))
        for info in ({"prefix_cache": "0"}, {"prefix_cache": "x"}, {"prefix_cache": None}):
            self.assertFalse(slot_ckpt.engine_takes(Engine(info=info)), info)


class TheKeys(unittest.TestCase):
    def test_a_resolved_prefix_is_a_pin(self):
        self.assertEqual(slot_ckpt.keys({"strata_prefix": {"tokens": 1200}}), " pin=1200")

    def test_strata_checkpoint_false_is_ckpt_0(self):
        self.assertEqual(slot_ckpt.keys({"strata_checkpoint": False}), " ckpt=0")
        self.assertEqual(slot_ckpt.keys({"strata_checkpoint": True}), "")

    def test_both(self):
        self.assertEqual(slot_ckpt.keys({"strata_prefix": {"tokens": 64}, "strata_checkpoint": False}), " pin=64 ckpt=0")

    def test_nothing_asked_nothing_sent(self):
        for sampling in ({}, {"strata_prefix": {}}, {"strata_prefix": {"tokens": 0}}, {"strata_prefix": {"tokens": True}},
                         {"strata_prefix": {"messages": 2}}, {"strata_prefix": "x"}):
            self.assertEqual(slot_ckpt.keys(sampling), "", sampling)


class SamplingKeys(unittest.TestCase):
    SAMPLING = {"temperature": 0.7, "strata_prefix": {"tokens": 512}, "strata_checkpoint": False}

    def test_the_published_engine_gets_what_it_got(self):
        keys = StrataEngine.sampling_keys(dict(self.SAMPLING), q4s=True)
        self.assertNotIn("pin=", keys)
        self.assertNotIn("ckpt=", keys)
        self.assertEqual(keys, StrataEngine.sampling_keys({"temperature": 0.7}, q4s=True))

    def test_an_engine_with_checkpoints_gets_pin_and_ckpt(self):
        keys = StrataEngine.sampling_keys(dict(self.SAMPLING), q4s=True, q4_ckpt=True)
        self.assertTrue(keys.endswith(" pin=512 ckpt=0"), keys)
        self.assertIn("temperature=0.7", keys)


if __name__ == "__main__":
    unittest.main()

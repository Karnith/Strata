"""serve/test_slot_trace.py - STRATA_SLOT_TRACE (the story-engine fork, phase 1a): one line per request about its slot,
with counts, times and hashes only; nothing when the variable is not set.

    python -m pytest terminal/serve/test_slot_trace.py
"""
from __future__ import annotations

import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from serve import slot_sessions, slot_trace  # noqa: E402
from serve.server import StrataEngine  # noqa: E402


def engine(held):
    e = object.__new__(StrataEngine)
    e.batch = len(held)
    e.slot_held = [list(h) for h in held]
    e.slot_busy = [False] * len(held)
    e.slot_used = [0.0] * len(held)
    e.slot_cv = threading.Condition()
    return e


PROMPT = list(range(1000, 1300))
RECORD = {"id": "abc123", "reused": 250, "first_engine_token_s": 1.234, "output_tokens": 40, "finish": "stop"}


class Off(unittest.TestCase):
    def test_nothing_unless_asked(self):
        with mock.patch.object(slot_trace, "ON", False):
            c = threading.Event()
            slot_trace.note(c, slot=1)
            self.assertFalse(hasattr(c, "_strata_trace"))
            self.assertIsNone(slot_trace.line(c, PROMPT, {}, RECORD))


class Why(unittest.TestCase):
    def test_prefix_empty_other(self):
        e = engine([PROMPT[:250] + [7, 7], [], [5] * 300])
        self.assertEqual(slot_trace.why(e, 0, PROMPT, None), {"slot": 0, "why": "prefix", "held": 252, "match": 250})
        self.assertEqual(slot_trace.why(e, 1, PROMPT, None), {"slot": 1, "why": "empty", "held": 0, "match": 0})
        self.assertEqual(slot_trace.why(e, 2, PROMPT, None)["why"], "other")

    def test_a_short_match_is_not_a_prefix(self):
        e = engine([PROMPT[:10] + [9] * 100])
        self.assertEqual(slot_trace.why(e, 0, PROMPT, None)["why"], "other")

    def test_its_sessions_own_slot(self):
        e = engine([[], [5] * 300])
        slot_sessions.table(e).owner[1] = "p1:story"
        self.assertEqual(slot_trace.why(e, 1, PROMPT, "p1:story")["why"], "session")
        self.assertEqual(slot_trace.why(e, 1, PROMPT, "p1:narrator")["why"], "other")


class TheLine(unittest.TestCase):
    def test_the_fields_and_no_text(self):
        with mock.patch.object(slot_trace, "ON", True):
            c = threading.Event()
            slot_trace.note(c, wait_ctl=0.5)
            slot_trace.note(c, slot=2, why="prefix", held=252, match=250, wait_slot=0.0)
            sampling = {"strata_session": "p1:story", "strata_priority": "background", "reasoning_effort": "low",
                        "messages": [{"role": "user", "content": "SECRET STORY TEXT"}]}
            line = slot_trace.line(c, PROMPT, sampling, RECORD)
        self.assertTrue(line.startswith("[strata] trace: id=abc123 slot=2 why=prefix held=252 match=250 prompt=300 reused=250 "))
        for part in ("wait_ctl=0.50", "wait_slot=0.00", "first=1.23", "out=40", "finish=stop", "effort=low",
                     f"head={slot_trace.head_hash(PROMPT, 64)}", f"head1k={slot_trace.head_hash(PROMPT, 1024)}",
                     "session=p1:story", "priority=background"):
            self.assertIn(part, line)
        self.assertNotIn("SECRET", line)
        self.assertNotIn("1000,1001", line)

    def test_nothing_recorded_still_a_line(self):
        with mock.patch.object(slot_trace, "ON", True):
            line = slot_trace.line(threading.Event(), PROMPT, None, {"id": "x"})
        self.assertIn("slot=- why=- ", line)
        self.assertIn("alone=0 beside=0", line)
        self.assertIn("session=- priority=-", line)

    def test_the_context_it_took(self):
        with mock.patch.object(slot_trace, "ON", True):
            c = threading.Event()
            slot_trace.ctx(c, 300, 4096, 49152)
            self.assertIn("prompt=300 reused=250 ctx=4396/49152 ", slot_trace.line(c, PROMPT, {}, RECORD))
            c = threading.Event()
            slot_trace.ctx(c, 300, None, 0)                    # no max_tokens yet, the engine starting
            self.assertIn(" ctx=300/- ", slot_trace.line(c, PROMPT, {}, RECORD))
            self.assertIn(" ctx=- ", slot_trace.line(threading.Event(), PROMPT, {}, RECORD))
        with mock.patch.object(slot_trace, "ON", False):
            c = threading.Event()
            slot_trace.ctx(c, 300, 4096, 49152)
            self.assertFalse(hasattr(c, "_strata_trace"))

    def test_tokens_alone_and_beside(self):
        with mock.patch.object(slot_trace, "ON", True):
            c = threading.Event()
            for key in ("alone", "alone", "beside", "alone"):
                slot_trace.count(c, key)
            line = slot_trace.line(c, PROMPT, {}, RECORD)
        self.assertIn("out=40 alone=3 beside=1 finish=stop", line)
        with mock.patch.object(slot_trace, "ON", False):
            c = threading.Event()
            slot_trace.count(c, "alone")
            self.assertFalse(hasattr(c, "_strata_trace"))

    def test_the_moves_back_to_the_solo_path_then_the_drafts_last(self):
        with mock.patch.object(slot_trace, "ON", True):
            self.assertTrue(slot_trace.line(threading.Event(), PROMPT, {}, RECORD).endswith(" fixed=- back=0 drafts=-"))
            c = threading.Event()
            slot_trace.note(c, slot=2, why="empty")
            slot_trace.note(c, back=1)
            line = slot_trace.line(c, PROMPT, {}, RECORD)
        self.assertIn(" slot=2 why=empty ", line)                     # the slot it was read in stays
        self.assertTrue(line.endswith(" back=1 drafts=-"))

    def test_phase_9b_moves_from_slot_0_show_only_once_there_was_one(self):
        with mock.patch.object(slot_trace, "ON", True):
            c = threading.Event()
            slot_trace.note(c, back=3)
            slot_trace.note(c, back0=1)
            line = slot_trace.line(c, PROMPT, {}, RECORD)
        self.assertTrue(line.endswith(" back=3 back0=1 drafts=-"))

    def test_the_drafts_accepted_of_offered(self):
        with mock.patch.object(slot_trace, "ON", True):
            line = slot_trace.line(threading.Event(), PROMPT, {}, {**RECORD, "drafts_offered": 120, "drafts_accepted": 90})
            self.assertTrue(line.endswith(" drafts=90/120"))
            line = slot_trace.line(threading.Event(), PROMPT, {}, {**RECORD, "drafts_offered": 0, "drafts_accepted": 0})
            self.assertTrue(line.endswith(" drafts=0/0"))                # no drafting (a batch slot)

    def test_the_solo_path_never_replaces_a_slot_already_noted(self):
        """generate_batched notes the solo path with note_unset: a request back from a slot (back=), or a later pass of
        it (a thinking budget's wrap-up, a new generate call), keeps the slot it was read in."""
        with mock.patch.object(slot_trace, "ON", True):
            c = threading.Event()
            slot_trace.note_unset(c, slot="solo", why="solo")         # a request that starts on the solo path
            self.assertIn(" slot=solo why=solo ", slot_trace.line(c, PROMPT, {}, RECORD))
            slot_trace.note(c, slot=1, why="session", held=9, match=9)   # moved into a slot: that slot
            slot_trace.note_unset(c, slot="solo", why="solo")         # back on the solo path, or its next pass
            self.assertIn(" slot=1 why=session held=9 match=9 ", slot_trace.line(c, PROMPT, {}, RECORD))
        with mock.patch.object(slot_trace, "ON", False):
            c = threading.Event()
            slot_trace.note_unset(c, slot="solo")
            self.assertFalse(hasattr(c, "_strata_trace"))

    def test_the_effort(self):
        self.assertEqual(slot_trace.effort_of({"reasoning_effort": "high"}), "high")
        self.assertEqual(slot_trace.effort_of({"chat_template_kwargs": {"reasoning_effort": "medium"}}), "medium")
        self.assertEqual(slot_trace.effort_of({"chat_template_kwargs": {"enable_thinking": False}}), "none")
        self.assertEqual(slot_trace.effort_of({}), "-")

    def test_the_hashes_tell_beginnings_apart(self):
        self.assertEqual(slot_trace.head_hash(PROMPT, 64), slot_trace.head_hash(PROMPT[:64] + [1], 64))
        self.assertNotEqual(slot_trace.head_hash(PROMPT, 64), slot_trace.head_hash([1] + PROMPT, 64))


if __name__ == "__main__":
    unittest.main()

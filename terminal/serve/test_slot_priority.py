"""serve/test_slot_priority.py - strata_priority (the story-engine fork): a background request gives way to the others for the
control lines and for a free slot, for a while; nothing changes until a request is marked background.

    python -m pytest terminal/serve/test_slot_priority.py
"""
from __future__ import annotations

import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import serve.server as server  # noqa: E402
from serve import slot_priority  # noqa: E402
from serve.test_admit_order import engine_without_process  # noqa: E402


class TheField(unittest.TestCase):
    def test_two_words_and_anything_else_is_a_400(self):
        for req in ({}, {"strata_priority": None}, {"strata_priority": "foreground"}, {"strata_priority": "background"}):
            slot_priority.check_request(req)
        for bad in ("", "low", "Background", 1, ["background"]):
            with self.assertRaises(ValueError) as raised:
                slot_priority.check_request({"strata_priority": bad})
            self.assertTrue(str(raised.exception).startswith("strata_priority:"))

    def test_only_background_is_background(self):
        self.assertTrue(slot_priority.background({"strata_priority": "background"}))
        for sampling in ({}, {"strata_priority": "foreground"}, None, {"strata_priority": "x"}):
            self.assertFalse(slot_priority.background(sampling))


class BgKey(unittest.TestCase):
    """(Q4-DSTEP) bg=1 goes on a background request's BGEN keys, and only to a q4 engine whose INFO says decode_steps > 1."""

    class Engine:
        def __init__(self, q4s=True, info=None):
            self.q4s_engine = q4s
            self.info = info or {}

    def test_a_q4_engine_with_decode_steps_above_one(self):
        self.assertTrue(slot_priority.engine_takes_bg(self.Engine(info={"decode_steps": "4"})))

    def test_one_missing_or_odd_is_no(self):
        for info in ({}, {"decode_steps": "1"}, {"decode_steps": "0"}, {"decode_steps": "x"}, {"decode_steps": None}):
            self.assertFalse(slot_priority.engine_takes_bg(self.Engine(info=info)), info)

    def test_another_engine_never(self):
        self.assertFalse(slot_priority.engine_takes_bg(self.Engine(q4s=False, info={"decode_steps": "4"})))
        self.assertFalse(slot_priority.engine_takes_bg(object()))

    def test_the_key_only_on_background(self):
        bg = {"strata_priority": "background", "temperature": 0.7}
        fg = {"strata_priority": "foreground", "temperature": 0.7}
        self.assertIn(" bg=1", server.StrataEngine.sampling_keys(bg, q4s=True, q4_bg=True))
        self.assertNotIn("bg=", server.StrataEngine.sampling_keys(fg, q4s=True, q4_bg=True))
        self.assertNotIn("bg=", server.StrataEngine.sampling_keys({"temperature": 0.7}, q4s=True, q4_bg=True))
        self.assertNotIn("bg=", server.StrataEngine.sampling_keys(bg, q4s=True))            # (the engine does not take it)
        self.assertNotIn("bg=", server.StrataEngine.sampling_keys(bg, q4_bg=True))          # (only the q4 engine's keys)


class Queue(unittest.TestCase):
    """Requests wait for the control lines while a long read holds them; the order they take them in."""

    def setUp(self):
        self.e = engine_without_process(16)
        self.order, self.cancels = [], []
        self.order_lock = threading.Lock()

    def tearDown(self):
        for c in self.cancels:
            c.set()

    def take(self, name, plen, background=False, **kw):
        c = threading.Event()
        if background:
            c._strata_background = True
            with self.e.slot_cv:
                slot_priority.table(self.e).on = True
        self.cancels.append(c)

        def go():
            gen = self.e._take_control(c, plen, **kw)
            try:
                while True:
                    next(gen)
            except StopIteration as s:
                if s.value:
                    with self.order_lock:
                        self.order.append(name)
                    time.sleep(0.05)                # its read
                    self.e.ctl.release()
        threading.Thread(target=go, daemon=True).start()

    def until(self, cond, s=5.0):
        end = time.time() + s
        while time.time() < end and not cond():
            time.sleep(0.01)
        self.assertTrue(cond())

    def queue(self, *reqs):
        """(name, length, background, new) in arrival order; then the read ends."""
        self.assertTrue(self.e.ctl.acquire(timeout=1))
        for i, (name, plen, bg, new) in enumerate(reqs):
            self.take(name, plen, background=bg, new=new)
            self.until(lambda n=i + 1: self.e.waiting >= n)
            time.sleep(0.02)
        self.e.ctl.release()
        self.until(lambda: len(self.order) == len(reqs), s=15.0)
        return self.order

    def test_the_users_request_goes_before_the_background_ones(self):
        with mock.patch.object(server, "ADMIT_SHORT_FIRST", 0):
            order = self.queue(("update1", 20000, True, True), ("update2", 20000, True, True), ("entrance", 25000, False, True))
        self.assertEqual(order[0], "entrance")
        self.assertEqual(sorted(order[1:]), ["update1", "update2"])

    def test_a_request_without_the_field_is_foreground(self):
        with mock.patch.object(server, "ADMIT_SHORT_FIRST", 0):
            order = self.queue(("update", 500, True, True), ("claude code", 90000, False, True))
        self.assertEqual(order, ["claude code", "update"])

    def test_nothing_marked_nothing_changes(self):
        with mock.patch.object(server, "ADMIT_SHORT_FIRST", 0):
            order = self.queue(("a", 20000, False, True), ("b", 20000, False, True))
        self.assertEqual(sorted(order), ["a", "b"])
        self.assertFalse(slot_priority.on(self.e))
        self.assertFalse(server._admit_ordered(self.e, True))   # the server's own: whoever gets the lock first

    def test_with_short_first_background_still_comes_last(self):
        with mock.patch.object(server, "ADMIT_SHORT_FIRST", 8192), mock.patch.object(server, "ADMIT_MAX_WAIT_S", 60.0):
            order = self.queue(("short update", 500, True, True), ("long story", 25000, False, True), ("short chat", 300, False, True))
        self.assertEqual(order, ["short chat", "long story", "short update"])

    def test_a_background_continuation_gives_way_to_a_new_request(self):
        """A background request that comes back for the lines (new=False: it waited for a slot) still gives way."""
        with mock.patch.object(server, "ADMIT_SHORT_FIRST", 0):
            order = self.queue(("update, back from its slot wait", 20000, True, False), ("entrance", 25000, False, True))
        self.assertEqual(order, ["entrance", "update, back from its slot wait"])

    def test_never_held_back_for_good(self):
        with mock.patch.object(server, "ADMIT_SHORT_FIRST", 0), mock.patch.object(slot_priority, "WAIT_S", 0.2):
            self.assertTrue(self.e.ctl.acquire(timeout=1))
            self.take("update", 20000, background=True, new=True)
            self.until(lambda: self.e.waiting == 1)
            time.sleep(0.4)                          # past STRATA_PRIORITY_WAIT_S: it counts as foreground
            self.take("entrance", 25000, new=True)
            self.until(lambda: self.e.waiting == 2)
            self.e.ctl.release()
            self.until(lambda: len(self.order) == 2, s=15.0)
        self.assertEqual(sorted(self.order), ["entrance", "update"])   # both in turn, the update not held back

    def test_background_alone_is_not_held_back(self):
        with mock.patch.object(server, "ADMIT_SHORT_FIRST", 0):
            began = time.time()
            order = self.queue(("update1", 20000, True, True), ("update2", 20000, True, True))
        self.assertEqual(sorted(order), ["update1", "update2"])
        self.assertLess(time.time() - began, 5.0)


class Slots(unittest.TestCase):
    def engine(self):
        e = engine_without_process(3)
        slot_priority.table(e).on = True
        return e

    def rq(self, background):
        c = threading.Event()
        if background:
            c._strata_background = True
        return c

    def test_background_gives_way_while_a_foreground_request_waits_for_a_slot(self):
        e, fg, bg = self.engine(), self.rq(False), self.rq(True)
        self.assertFalse(slot_priority.gives_way_slot(e, bg, None))       # nobody waits
        slot_priority.slot_wait(e, fg, +1)
        self.assertTrue(slot_priority.gives_way_slot(e, bg, None))
        self.assertTrue(slot_priority.gives_way_slot(e, bg, time.monotonic() - 1.0))
        self.assertFalse(slot_priority.gives_way_slot(e, fg, None))       # foreground never does
        slot_priority.slot_wait(e, fg, -1)
        self.assertFalse(slot_priority.gives_way_slot(e, bg, None))

    def test_for_at_most_the_wait(self):
        e, fg, bg = self.engine(), self.rq(False), self.rq(True)
        slot_priority.slot_wait(e, fg, +1)
        with mock.patch.object(slot_priority, "WAIT_S", 0.5):
            self.assertFalse(slot_priority.gives_way_slot(e, bg, time.monotonic() - 1.0))

    def test_background_waiters_are_not_counted(self):
        e, bg = self.engine(), self.rq(True)
        slot_priority.slot_wait(e, bg, +1)
        self.assertEqual(slot_priority.table(e).fg_waiting, 0)
        slot_priority.slot_wait(e, self.rq(False), -1)
        self.assertEqual(slot_priority.table(e).fg_waiting, 0)            # never below 0

    def test_off_until_a_request_is_marked(self):
        e, fg, bg = engine_without_process(3), self.rq(False), self.rq(True)
        slot_priority.slot_wait(e, fg, +1)
        self.assertFalse(slot_priority.gives_way_slot(e, bg, None))


class TheRequestCheck(unittest.TestCase):
    def test_a_bad_priority_is_refused_with_the_other_checks(self):
        svc = object.__new__(server.Service)
        svc.engine = None                        # (not read for a request without loop_passes)
        with self.assertRaises(ValueError):
            svc.validate_loop_request({"strata_priority": "urgent"})
        svc.validate_loop_request({"strata_priority": "background"})


if __name__ == "__main__":
    unittest.main()

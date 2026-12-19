"""serve/test_slot_sessions.py - strata_session (the story-engine fork): the requests of one session keep to one slot.

    python -m pytest terminal/serve/test_slot_sessions.py
"""
from __future__ import annotations

import random
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from serve import slot_sessions  # noqa: E402
from serve.server import StrataEngine  # noqa: E402


def engine(batch=3):
    e = object.__new__(StrataEngine)          # pick_slot reads only the slot tables
    e.batch = batch
    e.slot_order = list(range(batch))
    e.slot_busy = [False] * batch
    e.slot_held = [[] for _ in range(batch)]
    e.slot_used = [0.0] * batch
    e.slot_group = [0] * batch
    e.slot_gs = 0
    e.slot_cv = threading.Condition()
    return e


def take(e, prompt, session=None, until=None):
    """A request picks its slot and runs there (busy), as generate_batched does."""
    with e.slot_cv:
        if session is not None:
            slot_sessions.table(e).on = True
        b = e.pick_slot(prompt, session=session, session_until=until)
        if b is not None:
            e.slot_busy[b] = True
            e._session_claim(b, session)
    return b


def done(e, b, held):
    e.slot_busy[b] = False
    e.slot_held[b] = list(held)
    e.slot_used[b] = time.time()


class TheField(unittest.TestCase):
    def test_a_name_is_accepted_and_anything_else_is_a_400(self):
        for req in ({}, {"strata_session": None}, {"strata_session": "p1:story"}, {"strata_session": "x" * 128}):
            slot_sessions.check_request(req)
        for bad in ("", "a b", "x" * 129, 7, ["a"], "naïve"):
            with self.assertRaises(ValueError) as raised:
                slot_sessions.check_request({"strata_session": bad})
            self.assertTrue(str(raised.exception).startswith("strata_session:"))

    def test_the_request_names_its_session(self):
        self.assertEqual(slot_sessions.session_of({"strata_session": "p1:story"}), "p1:story")
        self.assertIsNone(slot_sessions.session_of({}))
        self.assertIsNone(slot_sessions.session_of(None))


class NoSessionNoChange(unittest.TestCase):
    def test_until_a_request_names_a_session_the_choice_is_the_servers_own(self):
        rng = random.Random(7)
        plain, table = engine(4), engine(4)
        slot_sessions.table(table)            # a table made, but no request has named a session
        for _ in range(3000):
            busy = [b for b in range(4) if plain.slot_busy[b]]
            if busy and (rng.random() < 0.45 or len(busy) == 4):
                b = rng.choice(busy)
                held = [rng.randrange(5) for _ in range(rng.randrange(1, 6))]
                stamp = rng.random()
                for e in (plain, table):
                    e.slot_busy[b] = False
                    e.slot_held[b] = list(held)
                    e.slot_used[b] = stamp
                continue
            prompt = [rng.randrange(5) for _ in range(rng.randrange(1, 8))]
            got = [e.pick_slot(prompt) for e in (plain, table)]
            self.assertEqual(got[0], got[1])
            for e in (plain, table):
                e.slot_busy[got[0]] = True


class ASessionKeepsItsSlot(unittest.TestCase):
    def test_its_next_request_goes_back_to_its_slot(self):
        e = engine(3)
        b = take(e, [1, 2, 3], "p:story")
        done(e, b, [1, 2, 3, 9])
        other = take(e, [7, 8], "p:side")
        done(e, other, [7, 8])
        third = ({0, 1, 2} - {b, other}).pop()
        e.slot_held[third] = [4, 5, 6, 7, 8, 9]          # an open slot holds a longer start of what the story sends next
        self.assertEqual(e.pick_slot([4, 5, 6, 7, 8, 9, 10]), third)              # (a request of no session goes there)
        self.assertEqual(take(e, [4, 5, 6, 7, 8, 9, 10], "p:story"), b)           # the story keeps to its own slot

    def test_others_keep_off_a_live_sessions_slot_while_another_is_free(self):
        e = engine(3)
        story = take(e, [1, 2, 3], "p:story")
        done(e, story, [1, 2, 3])
        now = time.time()
        e.slot_held = [[40 + b] for b in range(3)]
        e.slot_held[story] = [1, 2, 3]
        e.slot_used = [now] * 3
        e.slot_used[story] = now - 100            # still live, and by age the one the server would take
        for _ in range(2):
            b = take(e, [50, 51])
            self.assertNotEqual(b, story)
            done(e, b, [50, 51])
        self.assertEqual(take(e, [1, 2, 3, 4], "p:story"), story)

    def test_when_every_free_slot_is_held_the_least_recently_used_session_gives_its_up(self):
        e = engine(3)
        for i, name in enumerate(("p:story", "p:narrator", "p:side")):
            b = take(e, [10 + i], name)
            done(e, b, [10 + i])
            time.sleep(0.002)
        oldest = slot_sessions.table(e).slot_of(e, "p:story", time.time())
        b = take(e, [99], "q:story")               # a second playthrough
        self.assertEqual(b, oldest)
        self.assertIsNone(slot_sessions.table(e).slot_of(e, "p:story", time.time()))
        self.assertEqual(slot_sessions.table(e).slot_of(e, "q:story", time.time()), b)

    def test_a_request_of_no_session_that_takes_a_sessions_slot_ends_its_hold(self):
        e = engine(2)
        a = take(e, [1], "p:story")
        done(e, a, [1])
        time.sleep(0.002)
        n = take(e, [2], "p:narrator")
        done(e, n, [2])
        b = take(e, [3])                          # nothing open: the least recently used session's slot
        self.assertEqual(b, a)
        self.assertIsNone(slot_sessions.table(e).slot_of(e, "p:story", time.time()))

    def test_a_hold_ends_after_the_idle_time(self):
        e = engine(2)
        a = take(e, [1], "p:story")
        done(e, a, [1])
        e.slot_used[a] = time.time() - slot_sessions.IDLE_S - 1
        e.slot_held[1 - a] = [9]
        e.slot_used[1 - a] = time.time()          # the other slot holds a chat used just now: by age, the story's is the one to take
        self.assertEqual(take(e, [5]), a)


class ItsSlotIsBusy(unittest.TestCase):
    def test_it_waits_for_its_slot_then_moves(self):
        e = engine(3)
        story = take(e, [1, 2, 3], "p:story")     # still running
        with e.slot_cv:
            waiting = e.pick_slot([1, 2, 3, 4], session="p:story", session_until=time.monotonic() + 60)
        self.assertIsNone(waiting)                # it waits for its own slot
        moved = take(e, [1, 2, 3, 4], "p:story", until=time.monotonic() - 1)
        self.assertIsNotNone(moved)
        self.assertNotEqual(moved, story)         # the wait is over: another slot, and the session lives there now
        self.assertEqual(slot_sessions.table(e).slot_of(e, "p:story", time.time()), moved)

    def test_a_request_with_no_time_to_wait_does_not_wait(self):
        e = engine(2)
        take(e, [1], "p:story")
        with e.slot_cv:
            self.assertIsNotNone(e.pick_slot([1, 2], session="p:story"))


class Phase9b(unittest.TestCase):
    """STRATA_SESSION_WAIT_CONTINUES: with the prefix cache on, a request waits for its session's busy slot only when its
    prompt continues the prompt that slot reads."""

    def busy(self, info):
        e = engine(3)
        e.info = info
        e.slot_prompt = [[] for _ in range(3)]
        b = take(e, [1, 2, 3, 4], "p:side")       # the session's long call, still running
        e.slot_prompt[b] = [1, 2, 3, 4]
        return e, b

    def pick(self, e, prompt):
        with e.slot_cv:
            return e.pick_slot(prompt, session="p:side", session_until=time.monotonic() + 60)

    def test_a_prompt_that_does_not_continue_it_takes_a_free_slot_at_once(self):
        with mock.patch.object(slot_sessions, "WAIT_CONTINUES", True):
            e, b = self.busy({"prefix_cache": "16384"})
            for prompt in ([1, 2, 9], [7, 8], [1, 2, 3, 4]):      # a shared start, none, the same prompt again
                with self.subTest(prompt=prompt):
                    got = self.pick(e, prompt)
                    self.assertIsNotNone(got)
                    self.assertNotEqual(got, b)

    def test_a_prompt_that_continues_it_still_waits(self):
        with mock.patch.object(slot_sessions, "WAIT_CONTINUES", True):
            e, b = self.busy({"prefix_cache": "16384"})
            self.assertIsNone(self.pick(e, [1, 2, 3, 4, 5]))
            with e.slot_cv:                       # its time is up: another slot, as before
                self.assertNotEqual(e.pick_slot([1, 2, 3, 4, 5], session="p:side", session_until=time.monotonic() - 1), b)

    def test_the_main_engines_conversation_cache_counts_too(self):
        with mock.patch.object(slot_sessions, "WAIT_CONTINUES", True):
            e, b = self.busy({"conversation_cache_mib": "12800"})
            got = self.pick(e, [1, 2, 9])
            self.assertIsNotNone(got)
            self.assertNotEqual(got, b)
            self.assertIsNone(self.pick(e, [1, 2, 3, 4, 5]))

    def test_without_the_switch_or_the_cache_it_waits_as_before(self):
        for on, info in ((False, {"prefix_cache": "16384"}), (False, {"conversation_cache_mib": "12800"}), (True, {}),
                         (True, {"prefix_cache": "0"}), (True, {"conversation_cache_mib": "0"})):
            with self.subTest(on=on, info=info), mock.patch.object(slot_sessions, "WAIT_CONTINUES", on):
                e, b = self.busy(info)
                self.assertIsNone(self.pick(e, [1, 2, 9]))


class SeenInMetrics(unittest.TestCase):
    def test_each_slot_names_its_session_only_once_sessions_are_on(self):
        e = engine(2)
        e.slot_live = [None, None]
        self.assertNotIn("session", e.slots_view()[0])
        b = take(e, [1], "p:story")
        done(e, b, [1])
        view = {v["slot"]: v for v in e.slots_view()}
        self.assertEqual(view[b]["session"], "p:story")
        self.assertIsNone(view[1 - b]["session"])


class TheLogSaysWhereASessionWent(unittest.TestCase):
    def test_a_line_when_a_session_gets_or_changes_its_slot_and_none_when_it_stays(self):
        e = engine(2)
        with mock.patch("builtins.print") as said:
            b = take(e, [1], "p:story")
            done(e, b, [1])
            take(e, [1, 2], "p:story")
        lines = [c.args[0] for c in said.call_args_list]
        self.assertEqual(lines, [f"[strata] session p:story: slot {b}"])


if __name__ == "__main__":
    unittest.main()

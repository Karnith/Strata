"""serve/slot_priority.py - strata_priority: a request a user waits for goes before background work (--parallel N).

The story-engine fork (docs/STORY_ENGINE_PLAN.md, phase 5).  A client marks a request:

    "strata_priority": "background"     (or "foreground", the same as no field)
    on /v1/chat/completions, /v1/responses and /v1/messages

A background request gives way in the two places where requests wait on a batch engine:

    - The control lines (one prompt read at a time): while a new request that is not background waits for them, a
      background one does not take them (StrataEngine._take_control).  With STRATA_ADMIT_SHORT_FIRST, the background
      ones also come last in its order (_admit_next).
    - A free slot: while a request that is not background waits for a slot, a background one does not take one.

A request without the field counts as foreground: a client that never sends it is served as before, and is never held
back for another client's background work.  A background request gives way for at most WAIT_S seconds in each place
(STRATA_PRIORITY_WAIT_S, default 60), counted from when it began to wait there; after that it counts as foreground, so it
is never held back for good.  Nothing is paused or stopped: a background request already reading or decoding goes on.
Until a request is marked background, nothing here runs: the order is the server's own.

Qwen4's strata-q4-lite does not give way inside a prompt read (it ignores BYIELD), so there a foreground request still
waits for the read under way, then goes first.
"""
from __future__ import annotations

import os
import time

FIELD = "strata_priority"
VALUES = ("foreground", "background")
WAIT_S = float(os.environ.get("STRATA_PRIORITY_WAIT_S", "60") or 0)


def check_request(req) -> None:
    """A bad strata_priority is a 400 before anything is sent (the message starts with the field's name)."""
    if not isinstance(req, dict) or req.get(FIELD) is None:
        return
    if req[FIELD] not in VALUES:
        raise ValueError(f'{FIELD}: "foreground" or "background"')


def background(sampling) -> bool:
    """The request (the request dict is the sampling dict) is marked background."""
    return isinstance(sampling, dict) and sampling.get(FIELD) == "background"


def engine_takes_bg(engine) -> bool:
    """(Q4-DSTEP) The engine is a strata-q4-lite whose INFO line says decode_steps=K with K > 1: it reads a background
    prompt more slowly beside a streamed answer, and is told which prompts are background with the BGEN key bg=1.
    The published engine refuses the key, so it goes to no other engine."""
    if getattr(engine, "q4s_engine", False) is not True:
        return False
    try:
        return int(((getattr(engine, "info", None) or {}).get("decode_steps")) or 1) > 1
    except (TypeError, ValueError):
        return False


def bg_key(sampling) -> str:
    """(Q4-DSTEP) The BGEN key of a background request ("" for any other)."""
    return " bg=1" if background(sampling) else ""


class Priorities:
    """One engine's state, read and written under its slot_cv.  Made once and kept across engine restarts, as the
    admission state is: requests waiting through a restart still count."""

    def __init__(self):
        self.on = False          # a request has been marked background since the server started
        self.fg_waiting = 0      # requests that are not background waiting for a free slot now


def table(engine) -> Priorities:
    t = engine.__dict__.get("slot_priority")
    if t is None:
        t = engine.slot_priority = Priorities()
    return t


def on(engine) -> bool:
    t = engine.__dict__.get("slot_priority")
    return bool(t is not None and t.on)


def is_background(rq) -> bool:
    """The request (its cancel Event, which carries the mark) is background."""
    return bool(getattr(rq, "_strata_background", False))


def held_back(rq, since: float, now: float) -> bool:
    """A background request that began to wait at `since` still gives way."""
    return is_background(rq) and now - since < WAIT_S


def rank(entry, now: float) -> int:
    """A waiter for the control lines ([length, arrival, new, prompt, request]): 1 while it gives way, else 0."""
    return 1 if len(entry) > 4 and held_back(entry[4], entry[1], now) else 0


def gives_way_ctl(engine, entry, waiting) -> bool:
    """(The caller holds slot_cv) This waiter for the control lines is background and still gives way, and a new request
    that does not give way is waiting for them too.  (Only new ones count: they never wait for anything else, so they
    always take the lines in the end.)"""
    if not on(engine):
        return False
    now = time.monotonic()
    if not rank(entry, now):
        return False
    return any(e is not entry and len(e) > 2 and e[2] and not rank(e, now) for e in waiting)


def gives_way_slot(engine, rq, since) -> bool:
    """(The caller holds slot_cv) This request is background and still gives way (`since`: when it began to wait for a
    slot, None when it has not waited yet), and a request that is not background is waiting for a slot."""
    if not on(engine) or not is_background(rq) or table(engine).fg_waiting <= 0:
        return False
    return since is None or time.monotonic() - since < WAIT_S


def slot_wait(engine, rq, step: int) -> None:
    """(The caller holds slot_cv) A request began (+1) or ended (-1) waiting for a free slot: counted when it is not
    background."""
    if is_background(rq):
        return
    t = table(engine)
    t.fg_waiting = max(0, t.fg_waiting + step)

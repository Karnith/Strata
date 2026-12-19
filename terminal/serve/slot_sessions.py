"""serve/slot_sessions.py - strata_session: the requests of one session keep to one batch slot (--parallel N).

The story-engine fork (docs/STORY_ENGINE_PLAN.md, phase 1b).  A client names a session in a request:

    "strata_session": "<name>"      on /v1/chat/completions, /v1/responses and /v1/messages

and the requests of that session go to the slot it was given, so what they share stays in that slot's cache.  It is a
hint, never state: the answer is the same in any slot; only the cache is kept or lost.

    - A session's slot is free: its request takes it.
    - Its slot is busy (the session's earlier request still runs): the request waits up to WAIT_S seconds for it
      (STRATA_SESSION_WAIT_S, default 5), then takes another slot as below, and the session moves there.
    - A request of a session without a slot, or of no session: a free slot no live session holds, chosen as the server
      always chose (the longest held start of its prompt, an empty slot, the one used longest ago).  Only when every
      free slot is held does it take the one whose session was used longest ago; that session loses it.
    - A session is live while its slot is busy or was used within IDLE_S seconds (STRATA_SESSION_IDLE_S, default 900).
    - Until a request names a session, nothing here runs: the slot choice is the server's own, unchanged.

Phase 9b's session wait (STRATA_SESSION_WAIT_CONTINUES=1, off unless set; docs/STORY_ENGINE_PLAN.md): with a cache
that every slot reads from on, a request waits for its session's busy slot only when its prompt continues the prompt
that slot reads (the slot's live state is then worth the wait).  Any other prompt takes a free slot at once: the cache
brings back what it shares in any slot.  That cache is strata-q4-lite's prefix cache (INFO prefix_cache) or the main
engine's conversation cache (INFO conversation_cache_mib): a batch admission reads its prompt through it and then
copies the state into its slot.  On p28 (strata-q4-lite) a session's short side call waited up to 5 s for the slot of
the session's long one, with two slots free, and shared 9 to 52 tokens with it; 132 such waits came to 525 s.  On
0.2.35's main engine (Qwen4, 2026-12-19) the first short call of such a session waited 5.2 s the same way.

(Phases 8, 9 and 9b's free moves from slot 0 were for strata-q4-lite, whose single request ran in slot 0 and which kept
no slot cache.  0.2.35 runs Qwen4 on the main engine, which has a slot cache and its own move back to the solo way, so
they are not carried over.)

Not covered: Inkling-2-Mini's own solo route (_inkling_route) does not look at sessions yet.
"""
from __future__ import annotations

import os
import re
import time

WAIT_S = float(os.environ.get("STRATA_SESSION_WAIT_S", "5") or 0)
IDLE_S = float(os.environ.get("STRATA_SESSION_IDLE_S", "900") or 900)
WAIT_CONTINUES = os.environ.get("STRATA_SESSION_WAIT_CONTINUES", "").strip() not in ("", "0")   # phase 9b (see above)
FIELD = "strata_session"
_NAME = re.compile(r"[!-~]{1,128}")      # visible ASCII, no spaces: it is written in the log and in /slots


def check_request(req) -> None:
    """A bad strata_session is a 400 before anything is sent (the message starts with the field's name)."""
    if not isinstance(req, dict) or req.get(FIELD) is None:
        return
    name = req[FIELD]
    if not isinstance(name, str) or not _NAME.fullmatch(name):
        raise ValueError(f"{FIELD}: a name of 1 to 128 visible ASCII characters without spaces")


def session_of(sampling) -> str | None:
    """The request's session (the request dict is the sampling dict), or None."""
    name = sampling.get(FIELD) if isinstance(sampling, dict) else None
    return name if isinstance(name, str) and _NAME.fullmatch(name) else None


class Sessions:
    """Which session holds each slot of one engine process (made again when the engine restarts, with its slot tables).
    Read and written under the engine's slot_cv."""

    def __init__(self, slots: int):
        self.owner: list[str | None] = [None] * slots
        self.on = False                  # a request has named a session since this engine started

    def live(self, engine, b: int, now: float) -> str | None:
        """Slot b's session while it lasts: its slot is busy, or was used within IDLE_S."""
        name = self.owner[b]
        if name is None:
            return None
        return name if engine.slot_busy[b] or now - engine.slot_used[b] <= IDLE_S else None

    def slot_of(self, engine, session: str, now: float) -> int | None:
        for b, name in enumerate(self.owner):
            if name == session and self.live(engine, b, now) == session:
                return b
        return None

    def allowed(self, engine, free: list[int], session: str | None, until: float | None, prompt=None) -> list[int]:
        """Of the free slots, the ones this request may take; [] = wait for the session's own slot (until `until`).
        (Phase 9b) `prompt`: with STRATA_SESSION_WAIT_CONTINUES, it waits only when it continues that slot's prompt."""
        now = time.time()
        if session is not None:
            mine = self.slot_of(engine, session, now)
            if mine is not None:
                if mine in free:
                    return [mine]
                if until is not None and time.monotonic() < until and worth_waiting(engine, mine, prompt):
                    return []
        open_ = [b for b in free if self.live(engine, b, now) in (None, session)]
        if open_:
            return open_
        return [min(free, key=lambda b: engine.slot_used[b])]     # every free slot is held: the least recently used session's

    def claim(self, slot: int, session: str | None) -> tuple[int | None, bool]:
        """The request of `session` (None: of none) takes `slot`.  Returns (the session's slot before, whether that changed)."""
        before = None
        if session is not None:
            for b, name in enumerate(self.owner):
                if name == session:
                    before = b
                    if b != slot:
                        self.owner[b] = None
        moved = session is not None and before != slot
        self.owner[slot] = session
        return before, moved


def prefix_cache(engine) -> bool:
    """The engine's INFO says a cache that every slot reads from is on: strata-q4-lite's prefix cache (prefix_cache) or
    the main engine's conversation cache (conversation_cache_mib), from which a prompt's start comes back in any slot."""
    info = getattr(engine, "info", None) or {}
    for key in ("prefix_cache", "conversation_cache_mib"):
        try:
            if int(info.get(key) or 0) > 0:
                return True
        except (TypeError, ValueError):
            pass
    return False


def worth_waiting(engine, b: int, prompt) -> bool:
    """(Phase 9b) Whether a request of slot b's session waits for that busy slot: always, as before, unless
    STRATA_SESSION_WAIT_CONTINUES is set and the engine's shared cache is on (prefix_cache above); then only when the
    prompt continues the prompt slot b reads (a slot's live state helps only a prompt that starts with all of it)."""
    if not (WAIT_CONTINUES and prefix_cache(engine)) or prompt is None:
        return True
    sps = getattr(engine, "slot_prompt", None) or []
    sp = sps[b] if b < len(sps) else []
    return bool(sp) and len(prompt) > len(sp) and list(prompt[:len(sp)]) == list(sp)


def table(engine) -> Sessions:
    """The engine's session table (made on first use, e.g. by an engine built without __init__ in a test)."""
    t = engine.__dict__.get("slot_sessions")
    if t is None or len(t.owner) != engine.batch:
        t = engine.slot_sessions = Sessions(engine.batch)
    return t


def on(engine) -> bool:
    t = engine.__dict__.get("slot_sessions")
    return bool(t is not None and t.on)

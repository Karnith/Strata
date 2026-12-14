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

Engines whose single request runs in slot 0 (Qwen4's strata-q4-lite: GEN is slot 0's conversation, with the MTP
drafter): a request that is alone goes the solo way only when slot 0 is the slot it would get, so a session living in
another slot is read there and slot 0's conversation stays for its own session.  The server then also records what a
solo request leaves in slot 0, as it does for Inkling (without it, slot 0's record would be stale after every solo
request on these engines).

Phase 8 (STRATA_Q4_SOLO_ALONE=1, off unless set): with the engine's prefix cache on (INFO prefix_cache), a request that
is alone takes the solo way, with the drafter, whichever session slot 0 holds.  The cache brings back the start of its
prompt (and later the start of the other session's), so keeping slot 0 for one session no longer saves a read; it cost
the drafter instead.  In storyaiapp's Q4E replay, 70% of the tokens were made by requests alone in their own slot at
about 100 tok/s, where the solo way runs at about 160.  The session claims slot 0 as any solo request does.

Phase 9 (STRATA_Q4_SOLO_AGAIN=1 with phase 8, off unless set): a request that started beside another one, in a batch
slot, goes back to the solo way once it is left alone, as upstream's engines with a slot cache do
(StrataEngine._may_go_solo; at most twice a request).  strata-q4-lite keeps no slot cache: the solo way resumes the
request from the prefix cache's entry its own read saved and reads the rest of its prompt (under 256 tokens) and what it
has written so far again.  In storyaiapp's Q4J replay, story calls that started while a check held slot 0 made 6,357
tokens alone in a batch slot at about 70 to 100 tok/s; the kept notes' update took 14 to 21 s there and 7 to 9 s on the
solo way.

Phase 9b (two switches, off unless set; docs/STORY_ENGINE_PLAN.md, "What the line found"):
    - STRATA_SESSION_WAIT_CONTINUES=1, with the engine's prefix cache on: a request waits for its session's busy slot
      only when its prompt continues the prompt that slot reads (the slot's live state is then worth the wait).  Any
      other prompt takes a free slot at once: the prefix cache brings back what it shares in any slot.  On p28 a
      session's short side call waited up to 5 s for the slot of the session's long one, with two slots free, and
      shared 9 to 52 tokens with it; 132 such waits came to 525 s.
    - STRATA_Q4_SOLO_AGAIN_SLOT0=1, with phase 9: a move from batch slot 0 back to the solo way does not count toward
      the two (at most SOLO_AGAIN_SLOT0_MAX of them).  The solo way is slot 0's conversation: strata-q4-lite goes on
      from the slot's live state and reads nothing again.  On p28 all 151 phase 9 lines were requests that had used
      both moves and then made 56,786 tokens alone in slot 0 at about half the solo way's speed.

Not covered: Inkling-2-Mini's own solo route (_inkling_route) does not look at sessions yet.
"""
from __future__ import annotations

import os
import re
import time

WAIT_S = float(os.environ.get("STRATA_SESSION_WAIT_S", "5") or 0)
IDLE_S = float(os.environ.get("STRATA_SESSION_IDLE_S", "900") or 900)
SOLO_ALONE = os.environ.get("STRATA_Q4_SOLO_ALONE", "").strip() not in ("", "0")   # phase 8 (see above)
SOLO_AGAIN = os.environ.get("STRATA_Q4_SOLO_AGAIN", "").strip() not in ("", "0")   # phase 9 (see above)
WAIT_CONTINUES = os.environ.get("STRATA_SESSION_WAIT_CONTINUES", "").strip() not in ("", "0")   # phase 9b (see above)
SOLO_AGAIN_SLOT0 = os.environ.get("STRATA_Q4_SOLO_AGAIN_SLOT0", "").strip() not in ("", "0")    # phase 9b (see above)
SOLO_AGAIN_SLOT0_MAX = 16       # (phase 9b) moves from slot 0 a request makes beside the two that count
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


def solo_alone(engine) -> bool:
    """(Phase 8) STRATA_Q4_SOLO_ALONE is set and the engine's INFO says its prefix cache is on: a request that is alone
    takes the solo way whichever session slot 0 holds."""
    return SOLO_ALONE and prefix_cache(engine)


def prefix_cache(engine) -> bool:
    """The engine's INFO says its prefix cache is on (strata-q4-lite: any slot resumes a prompt's start from it)."""
    try:
        return int(((getattr(engine, "info", None) or {}).get("prefix_cache")) or 0) > 0
    except (TypeError, ValueError):
        return False


def worth_waiting(engine, b: int, prompt) -> bool:
    """(Phase 9b) Whether a request of slot b's session waits for that busy slot: always, as before, unless
    STRATA_SESSION_WAIT_CONTINUES is set and the engine's prefix cache is on; then only when the prompt continues the
    prompt slot b reads (strata-q4-lite goes on from a slot's live state only for a prompt that starts with all of it)."""
    if not (WAIT_CONTINUES and prefix_cache(engine)) or prompt is None:
        return True
    sps = getattr(engine, "slot_prompt", None) or []
    sp = sps[b] if b < len(sps) else []
    return bool(sp) and len(prompt) > len(sp) and list(prompt[:len(sp)]) == list(sp)


def solo_again_slot0(engine) -> bool:
    """(Phase 9b) STRATA_Q4_SOLO_AGAIN_SLOT0 with phase 9: a move from batch slot 0 back to the solo way is not counted."""
    return SOLO_AGAIN_SLOT0 and solo_again(engine)


def solo_again(engine) -> bool:
    """(Phase 9) STRATA_Q4_SOLO_AGAIN is set, the engine is strata-q4-lite and phase 8 holds (its switch and the prefix
    cache): a request decoding alone in a batch slot goes back to the solo way."""
    return SOLO_AGAIN and getattr(engine, "q4s_engine", False) is True and solo_alone(engine)


def table(engine) -> Sessions:
    """The engine's session table (made on first use, e.g. by an engine built without __init__ in a test)."""
    t = engine.__dict__.get("slot_sessions")
    if t is None or len(t.owner) != engine.batch:
        t = engine.slot_sessions = Sessions(engine.batch)
    return t


def on(engine) -> bool:
    t = engine.__dict__.get("slot_sessions")
    return bool(t is not None and t.on)

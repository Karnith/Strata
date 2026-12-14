"""serve/slot_trace.py - STRATA_SLOT_TRACE=1: one line per finished request about its slot, with no text of the prompt.

The story-engine fork (docs/STORY_ENGINE_PLAN.md, phase 1a: "a trace line per request").  Off unless the variable is set
(any value but empty or 0); then the server prints, when a request ends:

    [strata] trace: id=... slot=1 why=prefix held=24812 match=24790 prompt=25034 reused=24790 wait_ctl=0.0 wait_slot=0.0
                    first=1.42 out=212 finish=stop effort=low head=3f9a12c0 head1k=91bd02aa session=p1:story priority=- fixed=- back=0

    slot       the batch slot it ran in, "solo" (the single request, slot 0 with the drafter), "-" (none).  A request
               moved from the solo path into a slot shows that slot; one that goes back to the solo path (back=), and a
               later pass of the request (a thinking budget's wrap-up), keep the slot it had
    why        how it got that slot: session (its session's own), prefix (the slot held the start of its prompt),
               empty, other (a slot holding something else), coalesced (read ahead with another request), solo
    held       tokens the slot held when it was chosen; match: how many of them begin the prompt
    prompt     the prompt's tokens; reused: the tokens the engine did not read again (its RESUME / DONE)
    ctx        the context the request took: its prompt and its answer's room (max_tokens, as the context check left it),
               of the engine's context per slot ("31340/49152"); the server refuses a request over it (a 400)
    wait_ctl   seconds waiting for the control lines (one prompt read at a time) before its first read
    wait_slot  seconds waiting for a free slot
    first      seconds to the engine's first token; out: tokens made; finish: stop, length, cancel ...
    alone      of those, the tokens made in a batch slot while no other slot was busy and nobody waited (where the single
               request's path, with the MTP drafter, would have been faster); beside: made in a slot beside others.
               The rest of `out` came from the single request's path
    effort     the request's reasoning_effort ("none" when thinking is off, "-" when it says nothing)
    head       a hash of its first 64 tokens; head1k: of its first 1,024 (how it begins, never what it says)
    session    its strata_session; priority: "background" or "-"
    fixed      strata_constrained: the answer's tokens the schema forbade and the server replaced ("-": not asked;
               serve/constrained.py)
    back       the times it went from a batch slot back to the single request's path once left alone (an engine with a
               slot cache, or Qwen4 with STRATA_Q4_SOLO_AGAIN; serve/slot_sessions.py phase 9).  `slot` stays the
               slot it was read in; its tokens after the move are the single path's.  back0 (phase 9b,
               STRATA_Q4_SOLO_AGAIN_SLOT0): of those, the moves from batch slot 0, which the limit of two does not
               count; shown only once there was one
    drafts     the MTP drafter's draft tokens "accepted/offered" over the request ("-": the engine reported none). On
               Qwen4 a fork-built strata-q4-lite reports them from the single request's path in a --parallel engine too

Only counts, times and hashes: a trace can be shared without sharing a story.  Nothing here changes what is served.
"""
from __future__ import annotations

import hashlib
import os

ON = os.environ.get("STRATA_SLOT_TRACE", "").strip() not in ("", "0")


def head_hash(ids, n: int) -> str:
    return hashlib.sha1(",".join(str(int(t)) for t in list(ids)[:n]).encode()).hexdigest()[:8]


def note(cancel, **kw) -> None:
    """Record figures on the request (its cancel Event) for its trace line."""
    if not ON or cancel is None:
        return
    t = getattr(cancel, "_strata_trace", None)
    if t is None:
        t = {}
        try:
            cancel._strata_trace = t
        except AttributeError:
            return
    t.update(kw)


def note_unset(cancel, **kw) -> None:
    """Record figures the request has none of yet (the first leg's slot: a later leg or pass keeps it)."""
    if not ON or cancel is None:
        return
    t = getattr(cancel, "_strata_trace", None) or {}
    note(cancel, **{k: v for k, v in kw.items() if k not in t})


def ctx(cancel, prompt_tokens: int, max_new, context) -> None:
    """The context the request takes (its prompt and its answer's room) of the engine's context, for its trace line."""
    if not ON or cancel is None:
        return
    note(cancel, ctx=f"{int(prompt_tokens) + int(max_new or 0)}/{int(context or 0) or '-'}")


def count(cancel, key: str) -> None:
    """Add one to a counter on the request (its cancel Event) for its trace line."""
    if not ON or cancel is None:
        return
    t = getattr(cancel, "_strata_trace", None)
    if t is None:
        t = {}
        try:
            cancel._strata_trace = t
        except AttributeError:
            return
    t[key] = t.get(key, 0) + 1


def why(engine, slot: int, prompt, session) -> dict:
    """(The caller holds slot_cv, before the slot is claimed) How the request got `slot`, and what the slot held."""
    held = list(engine.slot_held[slot]) if slot < len(engine.slot_held) else []
    match = 0
    for a, b in zip(held, prompt):
        if a != b:
            break
        match += 1
    owners = getattr(engine.__dict__.get("slot_sessions"), "owner", None)
    if session is not None and owners is not None and slot < len(owners) and owners[slot] == session:
        reason = "session"
    elif match >= 64:
        reason = "prefix"
    elif not held:
        reason = "empty"
    else:
        reason = "other"
    return {"slot": slot, "why": reason, "held": len(held), "match": match}


def drafts_of(record: dict) -> str:
    """The MTP drafter's work on the request, "accepted/offered" draft tokens from the engine's DONE lines; "-" when the
    engine said nothing.  0/0: no drafting (a batch slot, or logprobs)."""
    off, acc = record.get("drafts_offered"), record.get("drafts_accepted")
    return "-" if off is None or acc is None else f"{int(acc)}/{int(off)}"


def effort_of(sampling) -> str:
    if not isinstance(sampling, dict):
        return "-"
    ctk = sampling.get("chat_template_kwargs") if isinstance(sampling.get("chat_template_kwargs"), dict) else {}
    word = sampling.get("reasoning_effort") or ctk.get("reasoning_effort")
    if isinstance(word, str) and word:
        return word
    if ctk.get("enable_thinking") is False:
        return "none"
    return "-"


def line(cancel, ids, sampling, record: dict) -> str | None:
    """The request's trace line, or None (off, or nothing recorded)."""
    if not ON:
        return None
    t = getattr(cancel, "_strata_trace", None) or {}
    sampling = sampling if isinstance(sampling, dict) else {}

    def num(v, fmt="{:.2f}"):
        return "-" if v is None else (fmt.format(v) if isinstance(v, float) else str(v))
    fields = [
        ("id", record.get("id")), ("slot", t.get("slot", "-")), ("why", t.get("why", "-")), ("held", t.get("held", "-")),
        ("match", t.get("match", "-")), ("prompt", len(ids)), ("reused", record.get("reused")), ("ctx", t.get("ctx", "-")),
        ("wait_ctl", t.get("wait_ctl")), ("wait_slot", t.get("wait_slot", 0.0)), ("first", record.get("first_engine_token_s")),
        ("out", record.get("output_tokens")), ("alone", t.get("alone", 0)), ("beside", t.get("beside", 0)),
        ("finish", record.get("finish")), ("effort", effort_of(sampling)),
        ("head", head_hash(ids, 64)), ("head1k", head_hash(ids, 1024)),
        ("session", sampling.get("strata_session") or "-"),
        ("priority", "background" if sampling.get("strata_priority") == "background" else "-"),
        ("fixed", t.get("fixed", "-")), ("back", t.get("back", 0)),
        ("drafts", drafts_of(record)),
    ]
    if "back0" in t:            # (phase 9b) only once a move from slot 0 was not counted
        fields.insert(len(fields) - 1, ("back0", t["back0"]))     # (after back, before drafts)
    return "[strata] trace: " + " ".join(f"{k}={num(v)}" for k, v in fields)

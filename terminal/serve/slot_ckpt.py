"""(the story-engine fork) Slot checkpoints on Qwen4's engine (docs/STORY_ENGINE_PLAN.md, phase 4).

A strata-q4-lite built from the fork and started with ``STRATA_Q4_SLOT_CKPT=N`` (or ``--slot-ckpt N``) keeps up to N
checkpoints per slot (engine/src/q4lite/q4_ckpt.hpp) and says ``slot_ckpt=N`` in its INFO line. Only then does the
server send it the two keys the Strata engine already takes:

* ``pin=N``: the request's ``strata_prefix``, resolved to N tokens (``Service.resolve_prefix``): a checkpoint there.
* ``ckpt=0``: ``"strata_checkpoint": false``, a one-shot call: no turn checkpoint for it.

The published engine answers ``ERR unsupported key`` to both, so they are never sent to it: without ``slot_ckpt`` in
INFO nothing here changes what the server sends.
"""

from __future__ import annotations


def engine_takes(engine) -> bool:
    """The engine is a strata-q4-lite that keeps checkpoints: its INFO line says slot_ckpt=N (per slot) or prefix_cache=MIB
    (the cache any slot resumes from, q4_ckpt.hpp PrefixCache), with N or MIB above 0."""
    if getattr(engine, "q4s_engine", False) is not True:
        return False
    info = getattr(engine, "info", None) or {}
    for key in ("slot_ckpt", "prefix_cache"):
        try:
            if int(info.get(key) or 0) > 0:
                return True
        except (TypeError, ValueError):
            pass
    return False


def keys(sampling: dict) -> str:
    """The GEN keys of a request for an engine that keeps slot checkpoints ("" when it asks for nothing)."""
    out = ""
    prefix = sampling.get("strata_prefix")
    if isinstance(prefix, dict):
        n = prefix.get("tokens")
        if isinstance(n, int) and not isinstance(n, bool) and n > 0:
            out += f" pin={n}"
    if sampling.get("strata_checkpoint") is False:
        out += " ckpt=0"
    return out

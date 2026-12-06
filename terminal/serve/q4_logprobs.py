"""(the story-engine fork) logprobs on Qwen4's engine (docs/STORY_ENGINE_PLAN.md, phase 3).

A strata-q4-lite built from the fork writes an ``LP`` line after a token when a GEN / BGEN line asks with
``logprobs=K`` (and ``allowed=a,b,c``), in the Strata engine's format (engine/src/q4lite/q4_lp.hpp), and says
``logprobs=1`` in its INFO line. Only then does the server send it those keys and stop refusing the request; the
reading of the lines is the one every engine shares (server_parts/openai_api.py LogprobEntries). As with the Strata
engine, a request served in a batch slot gets logprobs only with ``max_tokens`` 1 (the server's own check).

The published engine answers ``ERR unsupported key`` to both keys: without ``logprobs`` in INFO a request for
logprobs is still a 400 (serve/qwen4_kind.py refuse), and nothing here changes what the server sends.
"""

from __future__ import annotations

from serve import qwen4_kind
from serve.server_parts.core import allowed_ids, top_logprobs


def engine_takes(engine) -> bool:
    """The engine is a strata-q4-lite that writes LP lines (its INFO line says logprobs=1)."""
    if getattr(engine, "q4s_engine", False) is not True:
        return False
    return str((getattr(engine, "info", None) or {}).get("logprobs", "")) == "1"


def bt_takes(engine) -> bool:
    """(Value probabilities) the engine also writes a slot's later tokens' logprobs, on their BT lines (INFO bt_logprobs=1):
    a request served in a batch slot gets them past its first token, so the server's max_tokens 1 rule does not apply."""
    return engine_takes(engine) and str((getattr(engine, "info", None) or {}).get("bt_logprobs", "")) == "1"


def keys(sampling: dict) -> str:
    """The GEN keys of a request for such an engine ("" when it asks for no logprobs): the Strata engine's two."""
    k = top_logprobs(sampling)
    if k is None:
        return ""
    out = f" logprobs={k}"
    ids = allowed_ids(sampling)
    if ids:
        out += " allowed=" + ",".join(str(i) for i in ids)
    return out


def refuse(engine, req: dict) -> None:
    """qwen4_kind.refuse, less the logprobs refusal when the engine writes LP lines (logit_bias is still refused)."""
    if not engine_takes(engine):
        qwen4_kind.refuse(engine, req)
    elif isinstance(req, dict) and req.get("logit_bias"):
        raise ValueError(qwen4_kind.REFUSED["logit_bias"])

"""(the story-engine fork) logprobs on a batch slot's later tokens (docs/STORY_ENGINE_PLAN.md, phase 3 and value
probabilities).

The engine writes a token's ``LP`` line on its ``BT`` line (``BT <slot> <id> LP ...``) when its INFO line says
``bt_logprobs=1``. Then a request served in a batch slot gets logprobs past its first token, and the server's
max_tokens 1 rule for logprobs with --parallel does not apply. On 0.2.29 the fork's strata-q4-lite did this; the main
engine of 0.2.35 does not say it yet, so the rule stands there.

The keys themselves (``logprobs=K``, ``allowed=a,b,c``) are the main engine's own (StrataEngine.sampling_keys).
"""

from __future__ import annotations


def bt_takes(engine) -> bool:
    """The engine writes a slot's later tokens' logprobs on their BT lines (INFO bt_logprobs=1)."""
    return str((getattr(engine, "info", None) or {}).get("bt_logprobs", "")) == "1"

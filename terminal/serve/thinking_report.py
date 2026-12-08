"""strata_thinking (the story-engine fork, docs/STORY_ENGINE_PLAN.md): what the reply's thinking did, on request.

`"strata_thinking": true` on /v1/chat/completions adds to the choice (on the last chunk when streamed):

    "strata_thinking": {"tokens": 715, "budget": 700, "ended": "budget"}

tokens   the tokens written while thinking, as usage.completion_tokens_details.reasoning_tokens counts them: when the
         budget closed the thinking, with the server's wrap-up (its closing sentence and </think>)
budget   the thinking budget the server applied: the request's reasoning_budget_tokens (or an alias), cut down when it
         leaves the answer too little of max_tokens; without one, the budget the server sets so the answer has room
         ("answer_room", from max_tokens 1024 on); null: none
ended    how the thinking ended: "model" (the model closed it itself), "budget" (it reached the budget and the server
         closed it with its wrap-up; the model answered after that), "unfinished" (the reply ended inside the thinking:
         max_tokens, a stop string, a cancel), null (no thinking)

Without the field, or with false, the request is served as before and the choice has no such key.  A value other than
true or false is a 400 before anything is sent.  Only counts: nothing of the thinking's text.
"""
from __future__ import annotations

FIELD = "strata_thinking"


def check_request(req) -> None:
    """A bad strata_thinking is a 400 (ValueError) before the engine is asked."""
    if isinstance(req, dict) and FIELD in req and not isinstance(req[FIELD], bool):
        raise ValueError(f"{FIELD} must be true or false, not {req[FIELD]!r}")


def asked(req) -> bool:
    return isinstance(req, dict) and req.get(FIELD) is True


def report(tokens, budget, wraps, inside) -> dict:
    """The choice's field.  tokens: the thinking's tokens; budget: the budget applied (None: none); wraps: the wrap-ups
    the server wrote; inside: the reply ended while the parser was still in the thinking."""
    if inside:
        ended = "unfinished"
    elif wraps:
        ended = "budget"
    elif tokens:
        ended = "model"
    else:
        ended = None
    return {FIELD: {"tokens": int(tokens or 0), "budget": int(budget) if budget else None, "ended": ended}}

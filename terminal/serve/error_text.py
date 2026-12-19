"""serve/error_text.py - strata_error_text: the model's own text in a structured answer's 502, for a client that asks.

The story-engine fork (docs/STORY_ENGINE_PLAN.md).  A structured answer (response_format json_schema / json_object) that
fails its check is a 502 with the reason only; the server checks the answer before anything records it, so the model's
text is kept nowhere, and a client cannot tell a refusal from a format error.  A request on /v1/chat/completions that
sends

    "strata_error_text": true

gets that text in the 502's error object, in fields of their own (never in `message`, which clients quote back):

    "error": {"type": "structured_output_failed", "code": "structured_output_failed", "message": "...",
              "model_text": "<the answer's content>", "model_reasoning": "<its reasoning, when it had any>"}

Streamed, the error object at the end of the stream carries them the same way.  Without the field, or with false,
nothing changes.  The text goes only to the client that asked: it is not printed, and the monitor's record of the request
keeps the error without it.  /v1/responses and /v1/messages do not take the field.
"""
from __future__ import annotations

FIELD = "strata_error_text"


def check_request(req) -> None:
    """A strata_error_text that is not true or false is a 400 before anything is sent."""
    if isinstance(req, dict) and req.get(FIELD) is not None and not isinstance(req[FIELD], bool):
        raise ValueError(f"{FIELD}: true or false")


def wants(req) -> bool:
    return isinstance(req, dict) and req.get(FIELD) is True


def attach(exc, message) -> None:
    """Keep the failed answer's text on the exception (structured_chunks), for fields() to give to a client that asked."""
    if not isinstance(message, dict):
        return
    try:
        exc.model_text = message.get("content") or ""
        exc.model_reasoning = message.get("reasoning_content") or ""
    except AttributeError:
        pass


def fields(exc, req) -> dict:
    """The error object's extra fields for this request: empty unless it asked and the text is known."""
    if not wants(req):
        return {}
    text = getattr(exc, "model_text", None)
    if text is None:
        return {}
    out = {"model_text": text}
    reasoning = getattr(exc, "model_reasoning", "")
    if reasoning:
        out["model_reasoning"] = reasoning
    return out

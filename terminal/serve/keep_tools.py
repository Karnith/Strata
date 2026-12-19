"""serve/keep_tools.py - strata_keep_tools: the tools stay in the prompt, and the reply calls none (the story-engine fork).

docs/STORY_ENGINE_PLAN.md, "Tools kept in the prompt".  A request on /v1/chat/completions with tools and

    "tool_choice": "none", "strata_keep_tools": true

is rendered with its tools, as the same request with tool_choice "auto" is.  Without the field, tool_choice "none" takes
the tools out of the prompt, and on Qwen4 that moves every token after the template's first turn (the tools are written
there): no cache entry of the calls that offer the same tools fits it, though the rest of the conversation is the same.

The reply still calls no tool.  The opening of a call (<tool_call>, one token on Qwen4) is never taken, in the thinking
or in the answer: when the model writes it, the server stops the engine, reads the model's 20 most likely tokens there
(a one-token pass with logprobs, as strata_constrained does at a token the schema forbids) and takes the most likely of
the others (greedy) or draws among them at the request's temperature.  The end of the reply is one of the others once
the answer has some text; before that it is not (a reply that wanted to call does not end empty).  After MAX_REPAIRS
refused openings, or when none of the 20 is another token, the reply ends there.  The choice says how many:

    "strata_keep_tools": {"replaced": 1}

and the STRATA_SLOT_TRACE line's fixed=N counts them (with strata_constrained's).  The request's other parts see a
request without tools, as with tool_choice "none" alone: the response_format directive does not speak of tools, and
strata_constrained holds the answer to its schema (its repairs never pick the opening either).

The field does nothing without tools or with another tool_choice (the tools are in the prompt then anyway).  A value
other than true or false is a 400, and so is the field with strata_mcp.
"""
from __future__ import annotations

from serve import constrained
from serve.frontend import tool_choice_of

FIELD = "strata_keep_tools"
OPENING = "<tool_call>"
MAX_REPAIRS = 32              # refused openings in one reply before it ends there


def check_request(req) -> None:
    if isinstance(req, dict) and req.get(FIELD) is not None and not isinstance(req.get(FIELD), bool):
        raise ValueError(f"{FIELD}: true or false")


def shown(req, tools):
    """The tools the prompt shows though the reply may call none: the request's own, when it has tools, tool_choice
    "none" and the field true.  None: the request is as before.  A bad value is a 400 (ValueError)."""
    check_request(req)
    if not tools or not isinstance(req, dict) or req.get(FIELD) is not True:
        return None
    if tool_choice_of(req.get("tool_choice"))[0] != "none":
        return None
    if req.get("strata_mcp"):
        raise ValueError(f"{FIELD} with strata_mcp is not supported")
    return tools


def opening_ids(tok) -> set:
    """The token of a call's opening; a 400 when this model's is not one token."""
    ids = tok.encode(OPENING, parse_special=True)
    if len(ids) != 1:
        raise ValueError(f"{FIELD}: this model's {OPENING} is not one token, so the server cannot keep calls out")
    return {ids[0]}


class NoCalls:
    """strata_keep_tools for one request: Service._run calls takes_in() with each token of the reply (thinking and
    answer), which refuses a call's opening, and fix() at a refused token.  `inner`: the request's strata_constrained
    Run, which goes on holding the answer to its schema."""

    def __init__(self, banned, tok, stop_ids, seed=None, inner=None):
        import random
        self.banned, self.tok, self.stop_ids = set(banned), tok, set(stop_ids or ())
        self.inner = inner
        if inner is not None:
            inner.deny = set(inner.deny) | self.banned
        self.calls, self.own, self.last, self.label = 0, 0, "", FIELD
        self.wrote = False                             # the answer has some text (the end may replace an opening)
        self.slip_state = None                         # the parser's state at the refused opening
        self.rng = random.Random(seed) if seed is not None else random.Random()

    @property
    def replaced(self) -> int:
        """Every token replaced in this reply (the trace's fixed=N)."""
        return self.own + (self.inner.replaced if self.inner is not None else 0)

    def _note(self, t: int, state) -> None:
        if state == "content" and not self.wrote and t not in self.stop_ids and self.tok.decode([t]).strip():
            self.wrote = True

    def takes_in(self, t: int, state) -> bool:
        if t in self.banned:
            self.slip_state = state
            return False
        if self.inner is not None and not self.inner.takes_in(t, state):
            self.slip_state = None
            return False
        self._note(t, state)
        return True

    def choice_fields(self) -> dict:
        """What the response's choice gets."""
        out = self.inner.choice_fields() if self.inner is not None else {}
        out[FIELD] = {"replaced": self.calls}
        return out

    def fix(self, engine, prompt, sampling, cancel, slip=None, lp_k=None, hold_key=None):
        """The model wrote `slip` at the end of `prompt` and it was not taken.  Returns (tokens, ended), as
        constrained.Run.fix: the tokens to take in its place, and whether the reply ends there."""
        if slip not in self.banned or (self.inner is not None and self.slip_state == "content"):
            # the schema refused it, or a call opens inside a structured answer: the schema's repair, which picks no
            # opening either (inner.deny)
            if slip in self.banned:
                self.calls += 1
            extra, ended = self.inner.fix(engine, prompt, sampling, cancel, slip=slip, lp_k=lp_k, hold_key=hold_key)
            self.label = self.inner.label if slip not in self.banned else FIELD
            self.last = self.inner.last if slip not in self.banned else "a call's opening in the answer: " + self.inner.last
            return extra, ended
        self.calls += 1
        self.own += 1
        self.label = FIELD
        if self.calls > MAX_REPAIRS:
            self.last = f"over {MAX_REPAIRS} calls' openings refused: the reply ends there"
            return [], True
        made, line, own = constrained.probe(engine, prompt, sampling, cancel, hold_key)
        first = made[0] if made else None
        cands = constrained.parse_lp(line, first) if first is not None else []
        allowed = [(i, v) for i, v in cands if i not in self.banned and (self.wrote or i not in self.stop_ids)]
        if not allowed:
            self.last = "no other token among the model's 20: the reply ends there"
            return [], True
        temperature = float((sampling or {}).get("temperature") or 0)
        pick = constrained.choose(allowed, temperature, self.rng)
        constrained.own_entry(own, pick, cands, lp_k)
        if pick[0] in self.stop_ids:
            self.last = f"a call's opening refused: the reply ends in its place, logprob {pick[1]:.2f}"
            return [], True
        if self.slip_state == "content":
            self._note(pick[0], "content")
        self.last = ("a call's opening refused: a token drawn among the others" if temperature > 0 else
                     "a call's opening refused: the most likely other token") + f", logprob {pick[1]:.2f}"
        return [pick[0]], False

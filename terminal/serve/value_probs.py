"""serve/value_probs.py - strata_value_probs: the probabilities where each enum or boolean value of a structured answer starts.

The story-engine fork (docs/STORY_ENGINE_PLAN.md, "Value probabilities").  storyaiapp's checks follow SemIf: a state, a
question and typed options in, a probability for each option out.  With one token a question the client reads each option's
probability from top_logprobs; in one structured answer that holds many questions the place to read is the first token of
each value.  A request on /v1/chat/completions with a json_schema response_format and

    "strata_value_probs": true

gets, in its choice beside the message, one entry for each value the schema makes an enum, a const or a boolean:

    "strata_value_probs": {
        "q1": {"value": "B", "token": " \\"B", "logprob": -0.04,
               "top_logprobs": [{"token": " \\"B", "logprob": -0.04, "bytes": [...]}, {"token": " \\"A", ...}, ...],
               "allowed_top_logprobs": [{"token": " \\"B", "logprob": -0.03, "bytes": [...]}, ...]},
        "slips[0].kind": {...}
    }

    - The entry is the token where the value's first character is (a string's, after its opening quote): that token, its
      logprob and its top_logprobs, as in OpenAI's logprobs.content.  The client maps the tokens to its options; where
      two options start with the same token, that value tells it nothing.
    - top_logprobs: the request's own top_logprobs, or TOP (10) when it names none.  The logprobs are the model's
      before temperature and penalties (as every logprob Strata gives).
    - allowed_top_logprobs: the entries of top_logprobs the schema allows at that place (an option of the enum, true or
      false; never a token that leaves the JSON or the value's type), renormalised so they sum to 1.  The same check as
      strata_constrained's (serve/constrained.py); there only when the schema is one it holds (no anyOf, $ref, ...),
      and left out from the first place where the answer's text is not what that check allows.
    - A path is the property names from the top, with [i] for an array's items ("slips[0].kind"); "$" is the answer itself.
    - The response's own "logprobs" stays out unless the request asked for it.
    - Without the field, or without a json_schema response_format, nothing changes.  A value whose token cannot be
      found (the reply's tokens do not spell its text) is left out.  A failed structured answer (the 502) has none.

The engine has to give a logprob for every token of the reply.  The fork's Qwen4 engine does in any slot (INFO
bt_logprobs=1: a batch slot's BT lines carry them); elsewhere a request in a batch slot is refused (400) as a longer
reply with logprobs is.  The single-request path decodes one token at a time when logprobs are asked (no MTP drafts).
Not on /v1/responses or /v1/messages.
"""
from __future__ import annotations

import bisect
import json
import math
import re
from dataclasses import dataclass

from serve import constrained
from serve.server_parts.core import top_logprobs
from serve.structured import extract_json

FIELD = "strata_value_probs"
TOP = 10                                          # top_logprobs when the request names none
NO_ENGINE = (f"{FIELD}: this engine gives logprobs in a batch slot only for max_tokens 1; the story-engine fork's Qwen4 "
             "engine (INFO bt_logprobs=1) gives them for every token")
_WS = re.compile(r"[ \t\n\r]*")
_DECODER = json.JSONDecoder()


@dataclass
class Ask:
    schema: dict
    strip: bool                                   # the request did not ask for logprobs itself: the response carries none


def check_request(req) -> None:
    """A strata_value_probs that is not true or false is a 400 before anything is sent."""
    if isinstance(req, dict) and req.get(FIELD) is not None and not isinstance(req.get(FIELD), bool):
        raise ValueError(f"{FIELD}: true or false")


def schema_of(req) -> dict | None:
    rf = req.get("response_format") if isinstance(req, dict) else None
    if not isinstance(rf, dict) or rf.get("type") != "json_schema":
        return None
    spec = rf.get("json_schema")
    schema = spec.get("schema") if isinstance(spec, dict) else None
    return schema if isinstance(schema, dict) else None


def ask(req) -> Ask | None:
    """The request asks (true, with a json_schema): it now asks the engine for logprobs too (top_logprobs TOP unless it
    named its own).  None: it does not ask, and the request is left as it was."""
    check_request(req)
    if not isinstance(req, dict) or req.get(FIELD) is not True:
        return None
    schema = schema_of(req)
    if schema is None:
        return None
    own = top_logprobs(req)                       # what the request asked for itself (None: no logprobs)
    req["logprobs"] = True
    req["top_logprobs"] = own or TOP              # (a request that asked with none gets TOP alternatives in its logprobs too)
    return Ask(schema=schema, strip=own is None)


# ---- the model's JSON with the place of every value

@dataclass
class _Node:
    kind: str                                     # "object", "array", "scalar"
    value: object = None                          # a scalar's value
    start: int = 0                                # where it starts in the text
    items: object = None                          # an object's [(key, node)], an array's [node]


def _ws(s: str, i: int) -> int:
    return _WS.match(s, i).end()


def _parse(s: str, i: int, depth: int = 0) -> tuple[_Node, int]:
    if depth > 64:
        raise ValueError("too deep")
    i = _ws(s, i)
    c = s[i]
    if c == "{":
        node, i = _Node("object", start=i, items=[]), _ws(s, i + 1)
        if s[i] == "}":
            return node, i + 1
        while True:
            if s[i] != '"':
                raise ValueError("a key")
            key, i = _DECODER.raw_decode(s, i)
            i = _ws(s, i)
            if s[i] != ":":
                raise ValueError("a colon")
            child, i = _parse(s, i + 1, depth + 1)
            node.items.append((key, child))
            i = _ws(s, i)
            if s[i] == ",":
                i = _ws(s, i + 1)
                continue
            if s[i] == "}":
                return node, i + 1
            raise ValueError("a comma or a brace")
    if c == "[":
        node, i = _Node("array", start=i, items=[]), _ws(s, i + 1)
        if s[i] == "]":
            return node, i + 1
        while True:
            child, i = _parse(s, i, depth + 1)
            node.items.append(child)
            i = _ws(s, i)
            if s[i] == ",":
                i += 1
                continue
            if s[i] == "]":
                return node, i + 1
            raise ValueError("a comma or a bracket")
    value, end = _DECODER.raw_decode(s, i)
    return _Node("scalar", value=value, start=i), end


# ---- the schema beside it

def _resolve(schema, root, seen=0):
    """$ref "#/..." followed (in the same schema), up to a depth."""
    while isinstance(schema, dict) and isinstance(schema.get("$ref"), str) and seen < 32:
        ref = schema["$ref"]
        if not ref.startswith("#"):
            return {}
        target = root
        for part in [p for p in ref[1:].split("/") if p]:
            part = part.replace("~1", "/").replace("~0", "~")
            target = target.get(part) if isinstance(target, dict) else None
        schema, seen = (target if isinstance(target, dict) else {}), seen + 1
    return schema if isinstance(schema, dict) else {}


def _branches(schema, root, depth=0) -> list:
    """The schema and those it combines (allOf / anyOf / oneOf), resolved."""
    s = _resolve(schema, root)
    out = [s]
    if depth < 8:
        for key in ("allOf", "anyOf", "oneOf"):
            for sub in s.get(key) or []:
                out += _branches(sub, root, depth + 1)
    return out


def _is_choice(branches, value) -> bool:
    for s in branches:
        if "const" in s and s["const"] == value and type(s["const"]) is type(value):
            return True
        if isinstance(s.get("enum"), list) and any(v == value and type(v) is type(value) for v in s["enum"]):
            return True
        t = s.get("type")
        if isinstance(value, bool) and (t == "boolean" or (isinstance(t, list) and "boolean" in t)):
            return True
    return False


def _walk(node: _Node, schema, root, path: str, out: list) -> None:
    branches = _branches(schema, root)
    if node.kind == "scalar":
        if _is_choice(branches, node.value):
            out.append((path, node))
        return
    if node.kind == "object":
        for key, child in node.items:
            sub = None
            for s in branches:
                props = s.get("properties")
                if isinstance(props, dict) and key in props:
                    sub = props[key]
                    break
            if sub is None:
                sub = next((s["additionalProperties"] for s in branches if isinstance(s.get("additionalProperties"), dict)), None)
            if sub is not None:
                _walk(child, sub, root, f"{path}.{key}" if path else key, out)
        return
    for i, child in enumerate(node.items):
        sub = None
        for s in branches:
            pre = s.get("prefixItems")
            if isinstance(pre, list) and i < len(pre):
                sub = pre[i]
                break
            if isinstance(s.get("items"), dict):
                sub = s["items"]
                break
        if sub is not None:
            _walk(child, sub, root, f"{path}[{i}]", out)


def compute(choice: dict, schema: dict) -> dict:
    """The value probabilities of a validated structured answer: its message's own text (before the server rewrote it)
    and its logprobs.content entries, which spell that text.  {} when they do not."""
    entries = ((choice.get("logprobs") or {}).get("content")) or []
    raw = (choice.get("message") or {}).get("content") or ""
    if not entries or "".join(e.get("token", "") for e in entries) != raw:
        return {}
    inner = extract_json(raw)
    base = raw.find(inner) if inner else -1
    if base < 0:
        return {}
    try:
        node, _ = _parse(inner, 0)
    except (ValueError, IndexError, RecursionError):
        return {}
    found: list = []
    _walk(node, schema, schema, "", found)
    starts, at = [], 0
    for e in entries:
        starts.append(at)
        at += len(e["token"])
    out = {}
    checker = constrained.Checker(schema) if constrained.unsupported(schema) is None else None
    fed = base                                                       # (the text the checker has read, up to here)
    for path, n in found:
        first = n.start + (1 if isinstance(n.value, str) else 0)     # a string's first character, after its quote
        if isinstance(n.value, str) and not n.value:
            continue                                                 # an empty string has no first character
        i = bisect.bisect_right(starts, base + first) - 1
        while i >= 0 and not entries[i]["token"]:
            i -= 1                                                   # (a token that made no text holds no character)
        if i < 0 or not (starts[i] <= base + first < starts[i] + len(entries[i]["token"])):
            continue
        e = entries[i]
        item = out[path or "$"] = {"value": n.value, "token": e["token"], "logprob": e["logprob"],
                                   "top_logprobs": e.get("top_logprobs") or []}
        if checker is not None and starts[i] >= fed:
            if checker.accept(raw[fed:starts[i]].encode("utf-8")):
                fed = starts[i]
                item["allowed_top_logprobs"] = _renormalised([a for a in item["top_logprobs"] if checker.allows(_bytes(a))])
            else:
                checker = None                                       # not what the schema allows: no lists from here on
    return out


def _bytes(entry) -> bytes:
    b = entry.get("bytes")
    return bytes(b) if isinstance(b, list) else str(entry.get("token", "")).encode("utf-8")


def _renormalised(entries: list) -> list:
    """The entries with their logprobs renormalised over them (they sum to 1)."""
    if not entries:
        return []
    top = max(e["logprob"] for e in entries)
    lse = top + math.log(sum(math.exp(e["logprob"] - top) for e in entries))
    return [{"token": e["token"], "logprob": e["logprob"] - lse, "bytes": list(_bytes(e))} for e in entries]

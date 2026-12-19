"""serve/constrained.py - strata_constrained: a structured answer the schema cannot be broken in (the story-engine fork).

docs/STORY_ENGINE_PLAN.md, "Constrained answers".  A request on /v1/chat/completions with a json_schema response_format and

    "strata_constrained": true

gets an answer the schema allows, token by token.  The server checks every token of the answer (never of the thinking) as
it arrives against the schema (Checker below: the JSON text so far must be the start of a value the schema allows).  At
the first token the schema forbids, it stops the engine, reads the model's 20 most likely tokens at that point (a
one-token pass with logprobs), takes the most likely the schema allows (greedy) or draws among them (sampled: their
probabilities renormalised at the request's temperature; top_p and top_k are not applied to this draw), and lets the
model go on from there.  Greedy, that is the answer a mask on every step would give, as long as an allowed token is
among the 20; no step the model gets right is touched, so the drafter, the slots and the prefix cache work as before.
A slip costs the probe and the next pass's read of the answer so far (on Qwen4, storyaiapp's decisions: 0 to 0.2 s an
answer, docs/STORY_ENGINE_PLAN.md).  When none of the 20 is allowed, or after MAX_REPAIRS slips, the server writes the
shortest way to a valid end itself (completed).  A text after the whole answer is not taken either: the answer ends
there (counted as one).  The choice says what happened:

    "strata_constrained": {"replaced": 1, "completed": false, "replacements": [
        {"path": "moved[0].about", "at": "value", "logprob": -14.2, "wanted": "ellis_ribs_fine"}]}

    path      the value the replaced token is in ("moved[0].about": property names from the top, [i] for an array's
              items, as strata_value_probs keys them); "$" is the answer itself
    at        "value", "key" (a key of the object at `path`), "between" (a comma, colon or closing bracket of the
              object or array at `path`) or "end" (text after the whole answer)
    logprob   the model's own logprob of the token put in (before temperature); null when the server wrote the end
              itself or ended the answer there
    wanted    what the model was writing there: the value or key as far as it had written it and on to its end (the
              probe reads on greedily, at most PEEK tokens; WANTED_MAX characters, without its quotes), or the
              slipped token's own text "between" and at the "end".  The answer's text, for the client only: the server's
              log has counts only

The request's STRATA_SLOT_TRACE line has fixed=N.  An answer cut by max_tokens stays cut (finish_reason "length").

What it holds to: type (object, array, string, integer, number, boolean, null, or a list of them), properties, required,
additionalProperties (false: only the listed keys), enum and const, items, minItems, maxItems, minimum, maximum,
exclusiveMinimum, exclusiveMaximum.  Each key once.  The answer is the bare JSON value (no fence, no text around it), with
at most WS_RUN blank characters in a row.  Inside a string only the quoting and escaping are held to; what the model
writes there is its own.  An integer is written without a fraction or exponent; a bounded number without an exponent.
Not held to while writing (the server's check after the answer still applies): pattern, format, minLength, maxLength,
multipleOf, uniqueItems.  A schema with anyOf, oneOf, allOf, $ref, not, if/then/else, patternProperties, prefixItems or
the like is a 400 when the field asks.  A request with tools is answered as before (the field does nothing).
"""
from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass

FIELD = "strata_constrained"
MAX_REPAIRS = 32              # slips in one answer before the server completes it itself
PROBE_TOP = 20                # the model's most likely tokens read at a slip
PEEK = 12                     # at a slip in a value or a key, the probe reads on (greedy) this far for `wanted`
WANTED_MAX = 200              # characters of `wanted`
WS_RUN = 64                   # blank characters in a row between the parts of the JSON
UNSUPPORTED = ("anyOf", "oneOf", "allOf", "$ref", "not", "if", "then", "else", "patternProperties", "prefixItems",
               "dependentSchemas", "dependentRequired", "unevaluatedProperties", "unevaluatedItems", "contains",
               "propertyNames", "$dynamicRef")
_TYPES = ("object", "array", "string", "integer", "number", "boolean", "null")
_WS = b" \t\n\r"
_INT_PREFIX = re.compile(rb"-?(0|[1-9][0-9]*)?")
_INT_DONE = re.compile(rb"-?(0|[1-9][0-9]*)")
_NUM_PREFIX = re.compile(rb"-?((0|[1-9][0-9]*)((\.[0-9]*)|(\.[0-9]+[eE][+-]?[0-9]*)|([eE][+-]?[0-9]*))?)?")
_NUM_PREFIX_NOEXP = re.compile(rb"-?((0|[1-9][0-9]*)(\.[0-9]*)?)?")
_NUM_DONE = re.compile(rb"-?(0|[1-9][0-9]*)(\.[0-9]+)?([eE][+-]?[0-9]+)?")


@dataclass
class Spec:
    schema: dict


def check_request(req) -> None:
    if isinstance(req, dict) and req.get(FIELD) is not None and not isinstance(req.get(FIELD), bool):
        raise ValueError(f"{FIELD}: true or false")


def unsupported(schema, depth: int = 0) -> str | None:
    """The first keyword of `schema` the checker cannot hold to while writing (None: none)."""
    if depth > 64:
        return "nesting deeper than 64"
    if isinstance(schema, bool):
        return None if schema else "a schema of false"
    if not isinstance(schema, dict):
        return "a schema that is not an object"
    for key in UNSUPPORTED:
        if key in schema:
            return key
    t = schema.get("type")
    for x in (t if isinstance(t, list) else [t] if t is not None else []):
        if x not in _TYPES:
            return f"type {x!r}"
    subs = list((schema.get("properties") or {}).values())
    for key in ("items", "additionalProperties"):
        if isinstance(schema.get(key), dict):
            subs.append(schema[key])
    if isinstance(schema.get("items"), list):
        return "items as a list"
    for sub in subs:
        why = unsupported(sub, depth + 1)
        if why:
            return why
    return None


def ask(req, tools=None) -> Spec | None:
    """The request asks (true, a json_schema, no tools): its Spec.  None: it does not.  A schema the checker cannot hold
    to is a 400 (ValueError) when the request asks."""
    check_request(req)
    if not isinstance(req, dict) or req.get(FIELD) is not True or tools:
        return None
    rf = req.get("response_format")
    spec = rf.get("json_schema") if isinstance(rf, dict) and rf.get("type") == "json_schema" else None
    schema = spec.get("schema") if isinstance(spec, dict) else None
    if not isinstance(schema, dict):
        return None
    why = unsupported(schema)
    if why:
        raise ValueError(f"{FIELD}: the schema uses {why}, which the server cannot hold an answer to while it is written")
    return Spec(schema=schema)


# ---- the checker: frames on a stack, each a tuple (cheap to copy)
#   ("V", schema)                         a value is next (blanks before it)
#   ("O", schema, phase, used, key)       an object: phase open / inkey / colon / val / after / comma
#   ("K", allowed, buf)                   an object's key being written: allowed = the keys' literal bytes left (None: any key)
#   ("A", schema, phase, count)           an array: phase open / val / after / comma
#   ("S", esc)                            a string's inside: esc 0, -1 after a backslash, 1..4 hex digits to come
#   ("L", options, matched)               one of some literals: options ((bytes, needs a delimiter after), ...)
#   ("N", integer, lo, hi, xlo, xhi, text)  a number

def _types(schema) -> tuple:
    t = schema.get("type") if isinstance(schema, dict) else None
    if t is None:
        return _TYPES
    return tuple(t) if isinstance(t, list) else (t,)


def _literal(v) -> tuple[bytes, bool]:
    text = json.dumps(v, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return text, isinstance(v, (int, float)) and not isinstance(v, bool)


def _bounds(schema):
    def num(k):
        v = schema.get(k)
        return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None
    lo, hi, xlo, xhi = num("minimum"), num("maximum"), num("exclusiveMinimum"), num("exclusiveMaximum")
    return lo, hi, xlo, xhi


def _in_range(v, lo, hi, xlo, xhi) -> bool:
    return ((lo is None or v >= lo) and (hi is None or v <= hi) and (xlo is None or v > xlo) and (xhi is None or v < xhi))


def _low(lo, xlo):
    """The tightest lower bound as (value, strict), or None."""
    c = [(v, strict) for v, strict in ((lo, False), (xlo, True)) if v is not None]
    return max(c) if c else None


def _high(hi, xhi):
    c = [(v, not strict) for v, strict in ((hi, False), (xhi, True)) if v is not None]
    if not c:
        return None
    v, loose = min(c)
    return v, not loose


def _meets_real(a, b, low, high) -> bool:
    """Some x with a <= x < b inside the bounds?"""
    lv, ls = a, False
    if low is not None and (low[0] > a or (low[0] == a and low[1])):
        lv, ls = low
    hv, hs = b, True
    if high is not None and (high[0] < b or (high[0] == b and high[1])):
        hv, hs = high
    return lv < hv or (lv == hv and not ls and not hs)


def _meets_int(a, b, low, high) -> bool:
    """Some integer x with a <= x <= b inside the bounds?"""
    il = a if low is None else max(a, (math.floor(low[0]) + 1) if low[1] else math.ceil(low[0]))
    ih = b if high is None else min(b, (math.ceil(high[0]) - 1) if high[1] else math.floor(high[0]))
    return il <= ih


def _reachable(text: bytes, integer: bool, lo, hi, xlo, xhi) -> bool:
    """Can a number that starts with `text` (a valid start, no exponent) still end inside the bounds?"""
    low, high = _low(lo, xlo), _high(hi, xhi)
    if low is None and high is None:
        return True
    neg = text.startswith(b"-")
    body = text[1:] if neg else text
    if neg:                                   # the bounds of the number's size: x = -m
        low, high = ((-high[0], high[1]) if high else None), ((-low[0], low[1]) if low else None)
    inf = float("inf")
    if not body:
        return _meets_int(0, inf, low, high) if integer else _meets_real(0, inf, low, high)
    if b"." in body:
        whole, frac = body.split(b".", 1)
        base = float(whole + b"." + (frac or b"0"))
        return _meets_real(base, base + 10.0 ** -len(frac), low, high)
    v = int(body)
    if body == b"0":
        return _meets_int(0, 0, low, high) if integer else _meets_real(0, 1, low, high)
    for k in range(0, 400):                   # v, then v and k more digits (and, not an integer, a fraction)
        a = v * 10 ** k
        if integer and _meets_int(a, (v + 1) * 10 ** k - 1, low, high):
            return True
        if not integer and _meets_real(a, (v + 1) * 10 ** k, low, high):
            return True
        if high is not None and a > high[0]:
            return False
    return False


def _plain(v) -> str:
    """A number written without an exponent."""
    text = f"{v:.6f}".rstrip("0").rstrip(".")
    return text if text not in ("", "-", "-0") else "0"


class Checker:
    """Is the text so far the start of a JSON value `schema` allows?  Fed bytes (a token's), it answers and keeps them only
    when every byte fits (accept); a rejected token leaves it as it was."""

    def __init__(self, schema: dict):
        self.stack: list[tuple] = [("V", schema)]     # (frames of several shapes: see the table above)
        self.done = False
        self.ws = 0

    def clone(self) -> "Checker":
        c = Checker.__new__(Checker)
        c.stack, c.done, c.ws = list(self.stack), self.done, self.ws
        return c

    def accept(self, data: bytes) -> bool:
        c = self.clone()
        for b in data:
            if not c._byte(b):
                return False
        self.stack, self.done, self.ws = c.stack, c.done, c.ws
        return True

    def allows(self, data: bytes) -> bool:
        """Would these bytes fit (the checker unchanged)?"""
        c = self.clone()
        return all(c._byte(b) for b in data)

    def can_end(self) -> bool:
        """May the answer end here (the stop token)?  A number at the very end is whole too."""
        if self.done:
            return True
        if len(self.stack) == 1 and self.stack[0][0] in ("N", "L"):
            c = self.clone()
            return c._close_scalar() and c.done
        return False

    def where(self) -> tuple[str, str]:
        """(path, at): the path of the value being written here ("moved[0].about", the property names from the top with
        [i] for an array's items; "$" for the answer itself) and what comes here: "value", "key" (that object's key),
        "between" (a comma, a colon or a closing bracket of that object or array) or "end" (after the whole answer)."""
        if self.done:
            return "$", "end"
        path = ""
        for fr in self.stack:
            if fr[0] == "O" and fr[2] == "val":
                path = f"{path}.{fr[4]}" if path else str(fr[4])
            elif fr[0] == "A" and fr[2] == "val":
                path = f"{path}[{fr[3]}]"
        top = self.stack[-1][0]
        return path or "$", "key" if top == "K" else "between" if top in ("O", "A") else "value"

    def writing(self) -> tuple[str, bytes]:
        """What is being written here: ("str", the string's or key's text so far, after its quote) or ("raw", the
        value's text so far: a number's digits, a literal's first letters)."""
        if self.done:
            return "raw", b""
        top = self.stack[-1]
        if top[0] == "K":
            return "str", top[2]
        if top[0] == "S":
            return "str", b""                          # (a free string's text is not kept)
        if top[0] == "L":
            lit, matched = top[1][0][0], top[2]
            return ("str", lit[1:matched]) if lit.startswith(b'"') and matched else ("raw", lit[:matched])
        if top[0] == "N":
            return "raw", top[6]
        return "raw", b""

    # -- one byte
    def _blank(self, b) -> bool:
        if b in _WS:
            self.ws += 1
            return self.ws <= WS_RUN
        return False

    def _byte(self, b: int) -> bool:
        while True:
            if self.done:
                return self._blank(b)
            top = self.stack[-1]
            kind = top[0]
            if kind == "S":
                return self._string(top, b)
            if kind == "K":
                return self._key(top, b)
            if kind in ("L", "N"):
                r = self._scalar(top, b)
                if r is None:                        # the scalar ended before this byte: the byte is the parent's
                    continue
                return r
            if b in _WS:
                return self._blank(b)
            self.ws = 0
            if kind == "V":
                r = self._value(top[1], b)
                if r is None:
                    continue                          # a literal or number frame was pushed: it takes the byte
                return r
            if kind == "O":
                return self._object(top, b)
            if kind == "A":
                r = self._array(top, b)
                if r is None:
                    continue
                return r
            return False

    def _pop_done(self) -> None:
        """The frame on top is a whole value: hand it to its parent."""
        self.stack.pop()
        if not self.stack:
            self.done = True
            return
        top = self.stack[-1]
        if top[0] == "O" and top[2] == "val":
            self.stack[-1] = ("O", top[1], "after", top[3] | {top[4]}, None)
        elif top[0] == "A" and top[2] == "val":
            self.stack[-1] = ("A", top[1], "after", top[3] + 1)

    def _value(self, schema, b):
        schema = schema if isinstance(schema, dict) else {}
        if "enum" in schema or "const" in schema:
            vals = schema["enum"] if isinstance(schema.get("enum"), list) else [schema.get("const")]
            self.stack[-1] = ("L", tuple(_literal(v) for v in vals), 0)
            return None
        types = _types(schema)
        c = bytes([b])
        if c == b"{" and "object" in types:
            self.stack[-1] = ("O", schema, "open", frozenset(), None)
            return True
        if c == b"[" and "array" in types:
            self.stack[-1] = ("A", schema, "open", 0)
            return True
        if c == b'"' and "string" in types:
            self.stack[-1] = ("S", 0)
            return True
        if c in b"tf" and "boolean" in types:
            self.stack[-1] = ("L", ((b"true", False), (b"false", False)), 0)
            return None
        if c == b"n" and "null" in types:
            self.stack[-1] = ("L", ((b"null", False),), 0)
            return None
        if c in b"-0123456789" and ("integer" in types or "number" in types):
            integer = "number" not in types
            self.stack[-1] = ("N", integer, *_bounds(schema), b"")
            return None
        return False

    @staticmethod
    def _max_items(schema):
        v = schema.get("maxItems")
        return v if isinstance(v, int) and not isinstance(v, bool) else None

    @staticmethod
    def _min_items(schema):
        v = schema.get("minItems")
        return v if isinstance(v, int) and not isinstance(v, bool) else 0

    def _string(self, top, b) -> bool:
        esc = top[1]
        if esc == -1:
            if b in b'"\\/bfnrt':
                self.stack[-1] = ("S", 0)
                return True
            if b == ord("u"):
                self.stack[-1] = ("S", 4)
                return True
            return False
        if esc > 0:
            if bytes([b]) in b"0123456789abcdefABCDEF" and b != 0:
                self.stack[-1] = ("S", esc - 1)
                return True
            return False
        if b == ord('"'):
            self._pop_done()
            return True
        if b == ord("\\"):
            self.stack[-1] = ("S", -1)
            return True
        return b >= 0x20

    # -- objects
    @staticmethod
    def _keys_left(schema, used):
        """The literal bytes of the keys still allowed (None: any key may come)."""
        props = schema.get("properties") if isinstance(schema.get("properties"), dict) else {}
        if schema.get("additionalProperties") is False:
            return tuple(json.dumps(k, ensure_ascii=False)[1:-1].encode("utf-8") for k in props if k not in used)
        return None

    @staticmethod
    def _missing(schema, used):
        req = schema.get("required") if isinstance(schema.get("required"), list) else []
        return [k for k in req if k not in used]

    def _object(self, top, b) -> bool:
        _, schema, phase, used, key = top
        c = bytes([b])
        if phase in ("open", "comma"):
            if c == b"}" and phase == "open" and not self._missing(schema, used):
                self._pop_done()
                return True
            if c == b'"':
                left = self._keys_left(schema, used)
                if left is not None and not left:
                    return False
                self.stack[-1] = ("O", schema, "inkey", used, None)
                self.stack.append(("K", left, b""))
                return True
            return False
        if phase == "colon":
            if c == b":":
                props = schema.get("properties") if isinstance(schema.get("properties"), dict) else {}
                if key in props:
                    sub = props[key]
                else:
                    extra = schema.get("additionalProperties")
                    sub = extra if isinstance(extra, dict) else {}
                self.stack[-1] = ("O", schema, "val", used, key)
                self.stack.append(("V", sub if isinstance(sub, dict) else {}))
                return True
            return False
        if phase == "after":
            if c == b",":
                left = self._keys_left(schema, used)
                if left is not None and not left:
                    return False                      # no key is left to write after a comma
                self.stack[-1] = ("O", schema, "comma", used, None)
                return True
            if c == b"}" and not self._missing(schema, used):
                self._pop_done()
                return True
            return False
        return False

    def _key(self, top, b) -> bool:
        _, left, buf = top
        parent = self.stack[-2]
        if left is not None:                          # only the listed keys: their literal bytes, then the quote
            if b == ord('"') and buf in left:
                name = json.loads(b'"' + buf + b'"')
                self.stack.pop()
                self.stack[-1] = ("O", parent[1], "colon", parent[3], name)
                return True
            nb = buf + bytes([b])
            if any(k.startswith(nb) for k in left):
                self.stack[-1] = ("K", left, nb)
                return True
            return False
        # any key: a string, each key once
        state = self._key_escape(buf)
        if state == 0 and b == ord('"'):
            try:
                name = json.loads(b'"' + buf + b'"')
            except ValueError:
                return False
            if name in parent[3]:
                return False
            self.stack.pop()
            self.stack[-1] = ("O", parent[1], "colon", parent[3], name)
            return True
        probe = Checker.__new__(Checker)
        probe.stack, probe.done, probe.ws = [("S", state)], False, 0
        if not probe._string(("S", state), b) or not probe.stack:
            return False
        self.stack[-1] = ("K", None, buf + bytes([b]))
        return True

    @staticmethod
    def _key_escape(buf: bytes) -> int:
        """The escape state at the end of a key's bytes (as _string keeps it)."""
        esc = 0
        for b in buf:
            if esc == -1:
                esc = 4 if b == ord("u") else 0
            elif esc > 0:
                esc -= 1
            elif b == ord("\\"):
                esc = -1
        return esc

    # -- arrays
    def _array(self, top, b):
        _, schema, phase, count = top
        c = bytes([b])
        mx, mn = self._max_items(schema), self._min_items(schema)
        items = schema.get("items") if isinstance(schema.get("items"), dict) else {}
        if phase == "open":
            if c == b"]":
                if count >= mn:
                    self._pop_done()
                    return True
                return False
            if mx == 0:
                return False
            self.stack[-1] = ("A", schema, "val", count)
            self.stack.append(("V", items))
            return None
        if phase == "after":
            if c == b"," and (mx is None or count < mx):
                self.stack[-1] = ("A", schema, "comma", count)
                return True
            if c == b"]" and count >= mn:
                self._pop_done()
                return True
            return False
        if phase == "comma":
            self.stack[-1] = ("A", schema, "val", count)
            self.stack.append(("V", items))
            return None
        return False

    # -- literals and numbers
    def _scalar(self, top, b):
        """True / False for the byte; None: the scalar was whole before it and is handed to the parent first."""
        if top[0] == "L":
            _, options, matched = top
            nxt = tuple(o for o in options if len(o[0]) > matched and o[0][matched] == b)
            if nxt:
                if all(len(o[0]) == matched + 1 and not o[1] for o in nxt):
                    self._pop_done()
                else:
                    self.stack[-1] = ("L", nxt, matched + 1)
                return True
            if any(len(o[0]) == matched and o[1] for o in options):
                self._pop_done()                     # a number literal, whole: the byte is the parent's
                return None
            return False
        _, integer, lo, hi, xlo, xhi, text = top
        nt = text + bytes([b])
        bounded = any(x is not None for x in (lo, hi, xlo, xhi))
        pat = _INT_PREFIX if integer else (_NUM_PREFIX_NOEXP if bounded else _NUM_PREFIX)
        if pat.fullmatch(nt) and (not bounded or _reachable(nt, integer, lo, hi, xlo, xhi)):
            self.stack[-1] = ("N", integer, lo, hi, xlo, xhi, nt)
            return True
        if self._number_whole(top):
            self._pop_done()
            return None
        return False

    @staticmethod
    def _number_whole(top) -> bool:
        _, integer, lo, hi, xlo, xhi, text = top
        if not (_INT_DONE if integer else _NUM_DONE).fullmatch(text):
            return False
        v = int(text) if integer else float(text)
        return math.isfinite(v) and _in_range(v, lo, hi, xlo, xhi)

    def _close_scalar(self) -> bool:
        top = self.stack[-1]
        if top[0] == "N" and self._number_whole(top):
            self._pop_done()
            return True
        if top[0] == "L" and any(len(o[0]) == top[2] and o[1] for o in top[1]):
            self._pop_done()
            return True
        return False

    # -- the shortest way to a valid end
    def completion(self, limit: int = 20000) -> bytes | None:
        """Bytes that take the answer from here to a valid end, the checker fed with them; None when none is found."""
        out = bytearray()
        c = self.clone()
        for _ in range(limit):
            if c.done:
                self.stack, self.done, self.ws = c.stack, c.done, c.ws
                return bytes(out)
            b = c._next_byte()
            if b is None:
                if len(c.stack) == 1 and c._close_scalar():
                    continue                          # a number at the root, whole
                return None
            if not c._byte(b):
                return None
            out.append(b)
        return None

    def _next_byte(self):
        top = self.stack[-1]
        kind = top[0]
        if kind == "S":
            return ord("n") if top[1] == -1 else ord("0") if top[1] > 0 else ord('"')
        if kind == "K":
            _, left, buf = top
            if left is None:
                parent = self.stack[-2]
                miss = [k for k in self._missing(parent[1], parent[3]) if k not in parent[3]]
                want = json.dumps(miss[0], ensure_ascii=False)[1:-1].encode() if miss else None
                if want is not None and want.startswith(buf) and len(want) > len(buf) and self._key_escape(buf) == 0:
                    return want[len(buf)]
                return ord('"') if self._key_escape(buf) == 0 else ord("0")
            parent = self.stack[-2]
            miss = [json.dumps(k, ensure_ascii=False)[1:-1].encode() for k in self._missing(parent[1], parent[3])]
            choice = next((k for k in miss if k.startswith(buf)), None) or next((k for k in left if k.startswith(buf)), None)
            return ord('"') if choice is None or choice == buf else choice[len(buf)]
        if kind == "L":
            _, options, matched = top
            o = options[0][0]
            if matched < len(o):
                return o[matched]
            return self._after_scalar()
        if kind == "N":
            _, integer, lo, hi, xlo, xhi, text = top
            if self._number_whole(top):
                return self._after_scalar()
            target = self._number_target(integer, lo, hi, xlo, xhi)
            if target.startswith(text) and len(target) > len(text):
                return target[len(text)]
            steps = b"0123456789" if integer or b"." in text else b"0123456789."
            for d in steps:                           # a byte that makes it whole, else one that keeps it reachable
                if self._number_whole(top[:6] + (text + bytes([d]),)):
                    return d
            for d in b"5123467890." if not integer and b"." not in text else b"5123467890":
                nt = text + bytes([d])
                if (_INT_PREFIX if integer else _NUM_PREFIX_NOEXP).fullmatch(nt) and _reachable(nt, integer, lo, hi, xlo, xhi):
                    return d
            return None
        if kind == "V":
            return self._first_byte(top[1])
        if kind == "O":
            _, schema, phase, used, key = top
            miss = self._missing(schema, used)
            if phase == "open":
                return ord('"') if miss else ord("}")
            if phase == "comma":
                return ord('"')
            if phase == "colon":
                return ord(":")
            if phase == "after":
                return ord(",") if miss else ord("}")
        if kind == "A":
            _, schema, phase, count = top
            if phase in ("open", "after"):
                need = count < self._min_items(schema)
                if phase == "open":
                    return self._first_byte(schema.get("items") if isinstance(schema.get("items"), dict) else {}) if need else ord("]")
                return ord(",") if need else ord("]")
            if phase == "comma":
                return self._first_byte(schema.get("items") if isinstance(schema.get("items"), dict) else {})
        return None

    def _after_scalar(self):
        c = self.clone()
        if not c._close_scalar():
            return None
        if c.done:
            return None
        return c._next_byte()

    def _first_byte(self, schema):
        schema = schema if isinstance(schema, dict) else {}
        if "enum" in schema or "const" in schema:
            vals = schema["enum"] if isinstance(schema.get("enum"), list) else [schema.get("const")]
            return _literal(vals[0])[0][0] if vals else None
        types = _types(schema)
        for t, b in (("null", "n"), ("boolean", "f"), ("integer", None), ("number", None), ("string", '"'), ("array", "["),
                     ("object", "{")):
            if t in types:
                if b is None:
                    return self._number_target(t == "integer", *_bounds(schema))[0]
                return ord(b)
        return None

    @staticmethod
    def _number_target(integer, lo, hi, xlo, xhi) -> bytes:
        """A short number inside the bounds (b"0" when none is found)."""
        low, high = _low(lo, xlo), _high(hi, xhi)
        cands = [0]
        if low is not None:
            cands += [low[0], math.floor(low[0]) + 1]
        if high is not None:
            cands += [high[0], math.ceil(high[0]) - 1]
        if low is not None and high is not None:
            cands.append((low[0] + high[0]) / 2)
        for v in cands:
            if integer and not float(v).is_integer():
                continue
            text = str(int(v)) if integer or float(v).is_integer() else _plain(v)
            if _in_range(int(text) if integer else float(text), lo, hi, xlo, xhi):
                return text.encode()
        return b"0"


# ---- one request's constraint inside Service._run

def parse_lp(line: str, token: int) -> list[tuple[int, float]]:
    """An engine LP line ("LP <logprob> id:logprob ...") as [(id, logprob)], the token itself first, each id once."""
    f = (line or "").split()
    if len(f) < 2 or f[0] != "LP":
        return []
    out, seen = [], set()
    try:
        pairs = [(token, float(f[1]))] + [(int(i), float(v)) for i, _, v in (x.partition(":") for x in f[2:])]
    except ValueError:
        return []
    for i, v in pairs:
        if i not in seen and math.isfinite(v):
            seen.add(i)
            out.append((i, v))
    return out


def probe(engine, prompt, sampling, cancel, hold_key=None, steps=1, go_on=None):
    """A greedy pass at the end of `prompt` that reads the model's PROBE_TOP most likely tokens at its first step, in the
    request's own slot.  Returns (made, line, own): its tokens (up to `steps`, on while `go_on(made)` says so), the
    engine's LP line of the first (None: none) and the request's own logprob entries (None: it asked for none), where
    the picked token's entry goes (own_entry).  strata_keep_tools (serve/keep_tools.py) repairs with it too."""
    import threading
    ev = threading.Event()
    for key in ("_strata_request_id", "_strata_key"):
        if hasattr(cancel, key):
            setattr(ev, key, getattr(cancel, key))
    mine = getattr(cancel, "_strata_lp_lines", None)
    solo = getattr(engine, "lp_lines", None)
    ps = {k: v for k, v in (sampling or {}).items() if k != hold_key}
    # greedy: the probe's tokens after its first are the model's most likely way on; its first token's logprobs are the
    # model's whatever the temperature, and the pick draws at the request's own
    ps.update({"logprobs": True, "top_logprobs": PROBE_TOP, "temperature": 0})
    ps.pop("allowed_token_ids", None)
    made = []
    gen = engine.generate(prompt, steps, ps, ev)
    try:
        for t in gen:
            if t is None:
                continue
            made.append(t)
            if go_on is None or not go_on(made):
                break
    finally:
        gen.close()
    lines = getattr(ev, "_strata_lp_lines", None)
    if lines is None:
        lines = getattr(engine, "lp_lines", None)
        lines = lines if getattr(lines, "owner", None) is ev else None
        if solo is not None and getattr(solo, "owner", None) is cancel:
            engine.lp_lines = solo                     # the request's own lines stay the engine's (LogprobEntries reads them)
    first = made[0] if made else None
    line = lines[0][1] if lines and first is not None and lines[0][0] == first else None
    own = mine if mine is not None else (solo if getattr(solo, "owner", None) is cancel else None)
    return made, line, own


def own_entry(own, pick, cands, lp_k) -> None:
    """The request's logprobs: the picked token's entry, from the probe's line (the lp_k most likely there)."""
    if lp_k is not None and own is not None:
        alts = " ".join(f"{i}:{v:.6f}" for i, v in sorted(cands, key=lambda p: -p[1])[:lp_k])
        own.append((pick[0], f"LP {pick[1]:.6f} {alts}".rstrip() + "\n"))


def choose(allowed: list, temperature: float, rng) -> tuple[int, float]:
    """The most likely of the allowed (greedy), or one drawn at the temperature among them."""
    if temperature <= 0 or len(allowed) == 1:
        return max(allowed, key=lambda p: p[1])
    top = max(v for _, v in allowed)
    weights = [math.exp((v - top) / temperature) for _, v in allowed]
    r = rng.random() * sum(weights)
    for pair, w in zip(allowed, weights):
        r -= w
        if r <= 0:
            return pair
    return allowed[-1]


class Run:
    """strata_constrained for one request: the checker, fed the answer's tokens (Service._run calls takes() with each
    token while the parser is in the answer), and the repair at a token it refuses (fix())."""
    label = "constrained"                              # (the server's log line at a repair)

    def __init__(self, schema: dict, tok, stop_ids, seed=None):
        import random
        self.checker = Checker(schema)
        self.tok, self.stop_ids = tok, set(stop_ids or ())
        self.replaced, self.completed, self.last = 0, False, ""
        self.replacements: list[dict] = []
        self.deny: set = set()                         # tokens a repair never picks (strata_keep_tools: a call's opening)
        self.rng = random.Random(seed) if seed is not None else random.Random()

    def bytes_of(self, t: int) -> bytes:
        if hasattr(self.tok, "token_bytes"):
            return self.tok.token_bytes(t)
        return self.tok.decode([t]).encode("utf-8")

    def takes(self, t: int) -> bool:
        """The token fits the schema (and the checker keeps it); False: it is not to be taken."""
        if t in self.stop_ids:
            return self.checker.can_end()
        return self.checker.accept(self.bytes_of(t))

    def takes_in(self, t: int, state) -> bool:
        """Service._run's check of each token: takes() in the answer (the parser's "content"); any token elsewhere."""
        return state != "content" or self.takes(t)

    def allows(self, t: int) -> bool:
        if t in self.stop_ids:
            return self.checker.can_end()
        return self.checker.allows(self.bytes_of(t))

    def result(self) -> dict:
        return {"replaced": self.replaced, "completed": self.completed, "replacements": self.replacements}

    def choice_fields(self) -> dict:
        """What the response's choice gets."""
        return {FIELD: self.result()}

    def fix(self, engine, prompt, sampling, cancel, slip=None, lp_k=None, hold_key=None):
        """The model wrote `slip`, a token the schema forbids, at the end of `prompt`.  Returns (tokens, ended): the tokens
        to take in its place (the checker has them), and whether the answer is whole there (no more generation).  Each
        call adds an entry to `replacements` (see the module's docstring)."""
        self.replaced += 1
        path, at = self.checker.where()
        mode, before = self.checker.writing()
        slip_bytes = self.bytes_of(slip) if slip is not None and slip not in self.stop_ids else b""
        entry = {"path": path, "at": at, "logprob": None, "wanted": ""}
        self.replacements.append(entry)
        if at in ("between", "end"):
            entry["wanted"] = slip_bytes.decode("utf-8", "replace")[:WANTED_MAX]
        if self.checker.done:                          # the answer was whole and the model went on: it ends there
            self.last = "the answer was whole: it ends there"
            return [], True
        pick, temperature = None, float((sampling or {}).get("temperature") or 0)
        if self.replaced <= MAX_REPAIRS:
            peek = at in ("value", "key")

            def go_on(made):                           # at a value or key, read on to its end for `wanted`
                return (made[-1] not in self.stop_ids and made[0] == slip     # (a probe that does not repeat the slip
                        and not heading(mode, before, b"".join(           # says nothing of it)
                            self.bytes_of(x) for x in made if x not in self.stop_ids))[1])
            made, line, own = probe(engine, prompt, sampling, cancel, hold_key, PEEK if peek else 1,
                                    go_on if peek else None)
            first = made[0] if made else None
            if peek:
                follow = made if first == slip else [slip] if slip is not None else []
                text = heading(mode, before, b"".join(self.bytes_of(x) for x in follow if x not in self.stop_ids))[0]
                entry["wanted"] = text.decode("utf-8", "replace")[:WANTED_MAX]
            cands = parse_lp(line, first) if first is not None else []
            allowed = [(i, v) for i, v in cands if i not in self.deny and self.allows(i)]
            if allowed:
                pick = choose(allowed, temperature, self.rng)
                own_entry(own, pick, cands, lp_k)
        elif at in ("value", "key"):
            entry["wanted"] = heading(mode, before, slip_bytes)[0].decode("utf-8", "replace")[:WANTED_MAX]
        if pick is not None:
            t = pick[0]
            entry["logprob"] = round(pick[1], 4)
            if t in self.stop_ids:
                self.last = f"the end the schema allows there, logprob {pick[1]:.2f}"
                return [], True
            self.checker.accept(self.bytes_of(t))
            self.last = ("a token drawn among those the schema allows" if temperature > 0
                         else "the most likely token the schema allows") + f", logprob {pick[1]:.2f}"
            return [t], False
        tail = self.checker.completion()
        if tail is None:
            self.last = "no valid end found: the answer ends as it is"
            return [], True
        self.completed = True
        self.last = "none of the model's 20 allowed: the shortest valid end written" if self.replaced <= MAX_REPAIRS \
            else f"over {MAX_REPAIRS} replaced: the shortest valid end written"
        return list(self.tok.encode(tail.decode("utf-8", "replace"))), True


def heading(mode: str, before: bytes, data: bytes) -> tuple[bytes, bool]:
    """The value or key the model was writing: `before` (what of it the checker had taken) and `data` (the model's
    bytes from the slip on), up to its end: a string's closing quote ("str", or "raw" text that opens with a quote),
    else a comma, a closing bracket or a line end.  Returns (its text without quotes, whether its end was reached)."""
    out = bytearray(before)
    in_str, esc = mode == "str", False
    for b in data:
        if in_str:
            if esc:
                esc = False
            elif b == 0x5C:                            # a backslash: the next byte is escaped
                esc = True
            elif b == 0x22:                            # the closing quote
                return bytes(out), True
            out.append(b)
        else:
            if not out and b in _WS:
                continue
            if not out and b == 0x22:
                in_str = True
                continue
            if b in b",}]\n":
                return bytes(out), True
            out.append(b)
        if len(out) >= WANTED_MAX:
            return bytes(out), True
    return bytes(out), False

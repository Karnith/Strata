"""Checks that share a start (2026-12-31, storyai's question 2: checks reuse 1.2% of their prompts on 0.2.48).
storyai's checks share a system message and the turn's situation and end with their own question and JSON schema
(strata_format_position "end").  Each turn here: 6 checks (6 questions and schemas) on a shared system message (about
1,200 tokens) and situation (about 800), then one unrelated call (another conversation in between, as the narrator is);
TURNS turns with a new situation each.  Twice: without a pin, then with the shared part pinned
(strata_prefix {"message": 1, "chars": len(situation)}: the system message and the situation), on new situations.
  Printed per mode: the first check of a turn and the other checks: prompt tokens and cached tokens (mean), the cached
  share, and how many reused nothing.  Counts and times only; neutral text.
  storyai's own layout (its answer, 2026-12-31): a two-sentence system message, the situation (about 2,000 tokens) as its
  own user message, the question as the next one, the schema at the end; pinned with strata_prefix {"messages": 2}.
    own        that layout, pinned, the unrelated call between turns
    storypins  that layout, pinned, and inside each turn two other conversations that pin their own long system
               message (about 6,500 and 3,000 tokens, as the narrator and her mind do): checks 1-2, the narrator-like
               call, checks 3-4, the mind-like call, checks 5-6.  Is the checks' pin still there after them?
    [M_CHECKPIN_MODES=nopin,pinned,own,storypins] python3 -I m_checkpin.py BASE_URL ENV_FILE TAG [TURNS]   (an error prints its status and the server's message)
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request

base, envf, tag = sys.argv[1:4]
turns = int(sys.argv[4]) if len(sys.argv) > 4 else 3
key = next(line.split("=", 1)[1].strip().strip('"').strip("'") for line in open(envf, encoding="utf-8") if line.startswith("STRATA_API_KEY="))
TREES = ["oak", "birch", "maple", "pine", "willow", "cedar", "elm", "ash"]
NAMES = ["Ada", "Bram", "Cora", "Dov", "Edda", "Finn", "Gale", "Hal"]


def lines(label, n, seed):
    return "\n".join(f"{label} {i}: {NAMES[(i + seed) % 8]} keeps the {TREES[(i * 3 + seed) % 8]} row with "
                     f"{NAMES[(i * 5 + seed) % 8]}, {10 + (i * 7 + seed) % 90} baskets, year {1900 + (i * 13 + seed) % 120}."
                     for i in range(n))


SYSTEM = "You check a story's state and answer in JSON only. The world's rules follow.\n" + lines("Rule", 44, 7)
S_STR, S_BOOL, S_INT = {"type": "string"}, {"type": "boolean"}, {"type": "integer", "minimum": 0, "maximum": 10}
QUESTIONS = [
    ("Is the rule 'nobody keeps more than 90 baskets' kept?", {"kept": S_BOOL, "reason": S_STR}),
    ("Who is present in the situation?", {"names": {"type": "array", "items": S_STR}}),
    ("What is the mood, from calm to tense?", {"mood": {"enum": ["calm", "uneasy", "tense"]}, "why": S_STR}),
    ("How much danger is there, 0 to 10?", {"danger": S_INT}),
    ("Does anyone break a rule? Name the rule.", {"broken": S_BOOL, "rule": S_STR}),
    ("What should happen next, in one sentence?", {"next": S_STR}),
]


def call(messages, schema=None, pin=None, max_tokens=240):
    b = {"model": "m", "messages": messages, "max_tokens": max_tokens, "temperature": 0.7, "stream": False, "reasoning_effort": "none"}
    if schema:
        b["response_format"] = {"type": "json_schema", "json_schema": {"name": "check", "strict": True, "schema": {
            "type": "object", "additionalProperties": False, "required": list(schema), "properties": schema}}}
        b["strata_format_position"] = "end"
    if pin:
        b["strata_prefix"] = pin
    r = urllib.request.Request(base + "/v1/chat/completions", data=json.dumps(b).encode(),
                               headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"})
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(r, timeout=900) as resp:
            j = json.loads(resp.read())
    except urllib.error.HTTPError as e:
        try:
            err = json.loads(e.read() or b"{}").get("error") or {}
        except ValueError:
            err = {}
        print(f"  error {e.code}: {err.get('type', '')}: {str(err.get('message', ''))[:160]}", flush=True)   # the server's words, no prompt text
        return {"error": e.code, "prompt": 0, "cached": 0, "wall": time.monotonic() - t0}
    u = j.get("usage") or {}
    return {"prompt": u.get("prompt_tokens") or 0, "cached": (u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0,
            "wall": time.monotonic() - t0}


def mode(name, pinned, seed0):
    first, rest, errors = [], [], 0
    for t in range(turns):
        situation = "The situation now:\n" + lines("Line", 27, seed0 + t)
        for q, (question, schema) in enumerate(QUESTIONS):
            pin = {"message": 1, "chars": len(situation)} if pinned else None
            r = call([{"role": "system", "content": SYSTEM},
                      {"role": "user", "content": situation + "\n\nQuestion: " + question}], schema, pin)
            errors += "error" in r
            (first if q == 0 else rest).append(r)
        call([{"role": "system", "content": "You write one plain sentence."},           # another conversation in between
              {"role": "user", "content": lines("Note", 90, seed0 + 50 + t) + "\n\nSum it up in one sentence."}])

    def line(label, rows):
        p = sum(r["prompt"] for r in rows) / max(1, len(rows))
        c = sum(r["cached"] for r in rows) / max(1, len(rows))
        return (f"{label} {len(rows)}: prompt {p:.0f} cached {c:.0f} ({100 * c / max(1, p):.0f}%) reused none "
                f"{sum(1 for r in rows if not r['cached'])}, wall {sum(r['wall'] for r in rows) / max(1, len(rows)):.2f} s")
    print(f"{tag} {name}: {line('first checks', first)} | {line('other checks', rest)} | errors {errors}", flush=True)


SHORT_SYSTEM = "You check a story's state. Answer in JSON only."
NARRATOR_LIKE = "You narrate a story about orchards. Its desk and scene follow.\n" + lines("Desk", 230, 11)
MIND_LIKE = "You are a character's mind in a story about orchards. What she knows follows.\n" + lines("Known", 105, 13)


def other(system, seed):
    """Another conversation that pins its own system message (the narrator, her mind)."""
    return call([{"role": "system", "content": system},
                 {"role": "user", "content": lines("Now", 12, seed) + "\n\nWrite one sentence."}], pin={"messages": 1}, max_tokens=40)


def own_layout(name, seed0, story_pins):
    first, rest, others, errors = [], [], [], 0
    for t in range(turns):
        situation = "The passage:\n" + lines("Line", 70, seed0 + t)
        for q, (question, schema) in enumerate(QUESTIONS):
            if story_pins and q in (2, 4):
                others.append(other(NARRATOR_LIKE if q == 2 else MIND_LIKE, seed0 + 10 * t + q))
            r = call([{"role": "system", "content": SHORT_SYSTEM}, {"role": "user", "content": situation},
                      {"role": "user", "content": "Question: " + question}], schema, {"messages": 2})
            errors += "error" in r
            (first if q == 0 else rest).append(r)
        if not story_pins:
            call([{"role": "system", "content": "You write one plain sentence."},
                  {"role": "user", "content": lines("Note", 90, seed0 + 50 + t) + "\n\nSum it up in one sentence."}])

    def line(label, rows):
        p = sum(r["prompt"] for r in rows) / max(1, len(rows))
        c = sum(r["cached"] for r in rows) / max(1, len(rows))
        return (f"{label} {len(rows)}: prompt {p:.0f} cached {c:.0f} ({100 * c / max(1, p):.0f}%) reused none "
                f"{sum(1 for r in rows if not r['cached'])}, wall {sum(r['wall'] for r in rows) / max(1, len(rows)):.2f} s")
    extra = f" | {line('pinned others', others)}" if others else ""
    print(f"{tag} {name}: {line('first checks', first)} | {line('other checks', rest)}{extra} | errors {errors}", flush=True)


print(f"m_checkpin {tag}: {turns} turns x {len(QUESTIONS)} checks", flush=True)
modes = os.environ.get("M_CHECKPIN_MODES", "nopin,pinned").split(",")      # M_CHECKPIN_MODES=pinned: only the pinned turns
if "nopin" in modes:
    mode("no pin", False, 100)
if "pinned" in modes:
    mode("pinned", True, 200)
if "own" in modes:
    own_layout("own layout, pinned", 300, False)
if "storypins" in modes:
    own_layout("own layout, pinned, two other pins inside each turn", 400, True)

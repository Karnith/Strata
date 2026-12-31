"""Structured answers in storyai's shapes (a check and a perception call, each with a JSON schema), for upstream's token
masks (llguidance installed: every token is masked to the schema) against the check after the turn (no llguidance: a
broken answer is a 502). 12 calls one at a time, then 3 rounds of 4 at once; temperature 0.7 with seeds, effort none.
Counts and times only; neutral text.
    python3 -I m_json.py BASE_URL ENV_FILE TAG
"""
import json
import sys
import threading
import time
import urllib.error
import urllib.request

base, envf, tag = sys.argv[1:4]
key = next(line.split("=", 1)[1].strip().strip('"').strip("'") for line in open(envf, encoding="utf-8") if line.startswith("STRATA_API_KEY="))
TREES = ["oak", "birch", "maple", "pine", "willow", "cedar", "elm", "ash"]
NAMES = ["Ada", "Bram", "Cora", "Dov", "Edda", "Finn", "Gale", "Hal"]


def scene(seed, n=60):
    return "\n".join(f"Line {i}: {NAMES[(i + seed) % 8]} walks past the {TREES[(i * 3 + seed) % 8]} row with "
                     f"{NAMES[(i * 5 + seed) % 8]}, {10 + (i * 7 + seed) % 90} baskets, year {1900 + (i * 13 + seed) % 120}."
                     for i in range(n))


CHECK = {"type": "object", "additionalProperties": False, "required": ["kept", "reason", "names"],
         "properties": {"kept": {"type": "boolean"}, "reason": {"type": "string"},
                        "names": {"type": "array", "items": {"type": "string"}}}}
PERCEPT = {"type": "object", "required": ["mood", "facts", "score"],
           "properties": {"mood": {"enum": ["calm", "tense", "glad", "sad"]},
                          "facts": {"type": "array", "items": {"type": "object", "required": ["who", "what"],
                                                               "properties": {"who": {"type": "string"}, "what": {"type": "string"}}}},
                          "score": {"type": "integer", "minimum": 0, "maximum": 10}}}


def ask(i):
    if i % 2 == 0:
        return ([{"role": "system", "content": "You check a story's facts and answer in JSON only."},
                 {"role": "user", "content": f"{scene(i)}\n\nIs the rule 'nobody carries more than 90 baskets' kept? Name who appears."}],
                {"type": "json_schema", "json_schema": {"name": "check", "schema": CHECK, "strict": True}})
    return ([{"role": "system", "content": "You read a scene and report what a watcher perceives, in JSON only."},
             {"role": "user", "content": f"{scene(i)}\n\nGive the mood, up to four facts (who did what) and a score from 0 to 10."}],
            {"type": "json_schema", "json_schema": {"name": "perception", "schema": PERCEPT, "strict": True}})


def one(i, out, bar=None):
    msgs, rf = ask(i)
    b = {"model": "m", "messages": msgs, "response_format": rf, "max_tokens": 300, "temperature": 0.7, "seed": 100 + i,
         "stream": False, "reasoning_effort": "none"}
    r = urllib.request.Request(base + "/v1/chat/completions", data=json.dumps(b).encode(),
                               headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"})
    if bar:
        bar.wait()
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(r, timeout=900) as resp:
            j = json.loads(resp.read())
        wall = time.monotonic() - t0
        text = ((j.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
        try:
            obj = json.loads(text)
            ok = all(k in obj for k in (CHECK if i % 2 == 0 else PERCEPT)["required"])
        except ValueError:
            ok = False
        toks = (j.get("usage") or {}).get("completion_tokens") or 0
        out[i] = {"status": 200, "valid": ok, "wall": wall, "tokens": toks}
    except urllib.error.HTTPError as e:
        out[i] = {"status": e.code, "valid": False, "wall": time.monotonic() - t0, "tokens": 0,
                  "why": json.loads(e.read() or b"{}").get("error", {}).get("type", "")}


def summary(label, rows):
    n = len(rows)
    good = sum(1 for r in rows if r["status"] == 200 and r["valid"])
    bad502 = sum(1 for r in rows if r["status"] == 502)
    other = n - good - bad502
    toks = sum(r["tokens"] for r in rows)
    wall = sum(r["wall"] for r in rows)
    print(f"{tag} {label}: {n} calls, valid {good}, 502 {bad502}, other {other}; mean wall {wall / n:.2f} s; "
          f"{toks / wall if wall else 0:.0f} tok/s per call", flush=True)


solo = {}
for i in range(12):
    one(i, solo)
summary("one at a time", list(solo.values()))
together = []
for rnd in range(3):
    res = {}
    bar = threading.Barrier(4)
    ths = [threading.Thread(target=one, args=(20 + rnd * 4 + k, res, bar)) for k in range(4)]
    t0 = time.monotonic()
    for t in ths:
        t.start()
    for t in ths:
        t.join()
    span = time.monotonic() - t0
    print(f"{tag} 4 at once round {rnd + 1}: {sum(r['tokens'] for r in res.values()) / span:.0f} tok/s in all, "
          f"valid {sum(1 for r in res.values() if r['valid'])} of 4", flush=True)
    together += list(res.values())
summary("4 at once", together)

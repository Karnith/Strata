"""Pinned pictures (2026-12-31): do pictures sent again much later still come from the cache when their message is pinned?
storyai would send the world spine, character pictures or a map only when a call needs them, so between two such calls
many other conversations pass through the conversation cache's places.
  For pin in (yes, no): a narrator call with the system prompt, then the pictures in a message of their own, then the story
  (pinned: strata_prefix {"messages": 2}, the system prompt and the pictures); then CHURN other conversations of about
  1,664 tokens each (more than the cache's places); then the same system prompt and pictures with a new story.
  Printed: cached tokens and times of the second picture call. Counts and times only.
    M_PICS_FILES=GLOB[:GLOB] python3 -I m_picpin.py BASE_URL ENV_FILE TAG [CHURN]
"""
import base64
import glob
import json
import os
import sys
import time
import urllib.error
import urllib.request

base, envf, tag = sys.argv[1:4]
churn = int(sys.argv[4]) if len(sys.argv) > 4 else 70
key = next(line.split("=", 1)[1].strip().strip('"').strip("'") for line in open(envf, encoding="utf-8") if line.startswith("STRATA_API_KEY="))
TREES = ["oak", "birch", "maple", "pine", "willow", "cedar", "elm", "ash"]
COLORS = ["red", "blue", "green", "amber", "violet", "grey", "white", "copper"]


def filler(label, n, seed):
    return "\n".join(f"{label} {i}: the {TREES[(i + seed) % 8]} row by the {COLORS[(i * 3 + seed) % 8]} gate, "
                     f"{10 + (i * 7 + seed) % 90} rows, year {1900 + (i * 13 + seed) % 120}." for i in range(n))


def url(path):
    data = open(path, "rb").read()
    kind = "png" if data[:8] == b"\x89PNG\r\n\x1a\n" else "webp" if data[8:12] == b"WEBP" else "jpeg"
    return f"data:image/{kind};base64," + base64.b64encode(data).decode()


files = [f for g in os.environ.get("M_PICS_FILES", "").split(":") if g for f in sorted(glob.glob(g))][:4]
if not files:
    sys.exit("M_PICS_FILES names no pictures")
pics = [url(f) for f in files]


def call(messages, pin=None):
    b = {"model": "m", "messages": messages, "max_tokens": 4, "temperature": 0, "stream": False, "reasoning_effort": "none"}
    if pin:
        b["strata_prefix"] = {"messages": pin}
    r = urllib.request.Request(base + "/v1/chat/completions", data=json.dumps(b).encode(),
                               headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"})
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(r, timeout=900) as resp:
            j = json.loads(resp.read())
    except urllib.error.HTTPError as e:
        return {"error": e.code, "wall": time.monotonic() - t0}
    u = j.get("usage") or {}
    return {"prompt": u.get("prompt_tokens"), "cached": (u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0,
            "prompt_ms": (j.get("timings") or {}).get("prompt_ms") or 0, "wall": time.monotonic() - t0}


def narr(seed, story_seed, pin):
    system = f"World {seed}. You narrate a quiet story. Rules follow.\n" + filler("Rule", 200, seed)
    content = [{"type": "text", "text": "Reference pictures: the characters, then the world."}] + \
              [{"type": "image_url", "image_url": {"url": p}} for p in pics]
    msgs = [{"role": "system", "content": system}, {"role": "user", "content": content},
            {"role": "user", "content": "Story so far:\n" + filler("Scene", 30, story_seed) + "\nOpen the next scene in one sentence."}]
    return call(msgs, 2 if pin else None)


def other(seed):
    return call([{"role": "system", "content": f"Register {seed}.\n" + filler("Row", 60, seed)},
                 {"role": "user", "content": "Which gate has row 3?"}])


print(f"{tag}: {len(pics)} real pictures; {churn} other conversations between the two picture calls", flush=True)
for pin, seed in ((True, 7100), (False, 7200)):
    first = narr(seed, 1, pin)
    t0 = time.monotonic()
    errs = sum(1 for s in range(churn) if "error" in other(seed + 100 + s))
    mid = time.monotonic() - t0
    again = narr(seed, 2, pin)
    print(f"{tag} {'pinned' if pin else 'not pinned'}: first call prompt {first.get('prompt')}, cached {first.get('cached')}, "
          f"wall {first['wall']:.2f} s; {churn} others in {mid:.1f} s (errors {errs}); pictures again: prompt {again.get('prompt')}, "
          f"cached {again.get('cached')}, read {again.get('prompt_ms', 0):.0f} ms, wall {again['wall']:.2f} s", flush=True)

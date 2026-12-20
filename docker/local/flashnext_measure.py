"""LOCAL ADDITION (not upstream). Flash-Next speed and answers on one server, for the comparison of strata_latest (0.2.13,
port 8089) with strata_flashnext_main (0.2.35, port 8092; docker-compose.flashnext-main.yml). Run it once against each, the
other stopped (one container on the card at a time), and compare the lines. Neutral text only; it prints counts, times and
the short fixed answers, never the key.

    python3 -I flashnext_measure.py BASE_URL ENV_FILE TAG [--quick]
    e.g. python3 -I docker/local/flashnext_measure.py http://10.89.5.1:8092 /mnt/d/Strata/.env new

What it measures (every request is sent the same way to both servers):
  1. identity: the model id and the engine the server names (/v1/models, /props);
  2. answers: six fixed-answer questions at temperature 0 with thinking off (reasoning_effort none), checked;
  3. decode alone: 500 tokens (ignore_eos, temperature 0.7, seed 11), three rounds, then one of 2,000 tokens;
  4. two at once: two requests of 500 tokens started together, three rounds (both servers run 2 slots);
  5. prompt reading: one new prompt each of about 1k, 4k, 16k and 64k tokens (max_tokens 1), tokens per second; then the 16k
     prompt again with another question at its end (what the conversation cache brings back);
  6. thinking: one question with thinking at the model's default, its reasoning and answer lengths, tok/s and the answer.
--quick leaves out the 64k prompt and the 2,000-token decode.
"""
import json
import random
import sys
import threading
import time
import urllib.error
import urllib.request

args = [a for a in sys.argv[1:] if not a.startswith("--")]
QUICK = "--quick" in sys.argv
base, envf, tag = args[:3]
base = base.rstrip("/")
KEY = next(line.split("=", 1)[1].strip().strip('"').strip("'") for line in open(envf, encoding="utf-8")
           if line.startswith("STRATA_API_KEY="))


def req(path, body=None, timeout=1800):
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(base + path, data=data, headers={"Content-Type": "application/json",
                                                                 "Authorization": f"Bearer {KEY}"})
    try:
        return urllib.request.urlopen(r, timeout=timeout)
    except urllib.error.HTTPError as e:                  # say what the server answered, then stop
        say(f"{path}: HTTP {e.code}: {e.read().decode('utf-8', 'replace')[:300]}")
        raise


def say(text):
    print(f"{tag} {text}", flush=True)


def chat(messages, **kw):
    """One chat request, not streamed: (seconds, the answer's text, usage)."""
    body = {"model": "m", "messages": messages, **kw}
    t0 = time.monotonic()
    with req("/v1/chat/completions", body) as resp:
        out = json.load(resp)
    msg = out["choices"][0]["message"]
    return time.monotonic() - t0, msg, out.get("usage") or {}


def stream(messages, out, bar=None, **kw):
    """One streamed chat request: first content token, tokens, tok/s after the first token."""
    body = {"model": "m", "messages": messages, "stream": True, "stream_options": {"include_usage": True}, **kw}
    if bar:
        bar.wait()
    t0 = time.monotonic()
    first, toks, usage = None, 0, {}
    with req("/v1/chat/completions", body) as resp:
        for raw in resp:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data: ") or line == "data: [DONE]":
                continue
            ev = json.loads(line[6:])
            if ev.get("usage"):
                usage = ev["usage"]
                toks = usage.get("completion_tokens") or toks
            for c in ev.get("choices") or []:
                d = c.get("delta") or {}
                if first is None and (d.get("content") or d.get("reasoning_content") or d.get("reasoning")):
                    first = time.monotonic()
    end = time.monotonic()
    out.update(t0=t0, end=end, first=(first or end) - t0, toks=toks, usage=usage,
               tok_s=toks / max(end - (first or t0), 1e-6))
    return out


# ---- 1. identity
try:
    with req("/v1/models", timeout=30) as r:
        say("model ids: " + ", ".join(m.get("id", "?") for m in json.load(r).get("data", [])))
except (urllib.error.URLError, OSError) as e:
    say(f"the server does not answer at {base}: {e}")
    sys.exit(1)
try:
    with req("/props", timeout=30) as r:
        props = json.load(r)
    flat = {}

    def walk(d, pre=""):
        for k, v in d.items():
            if isinstance(v, dict):
                walk(v, pre + k + ".")
            elif isinstance(v, (str, int, float, bool)) and not any(s in k.lower() for s in ("key", "token", "secret")):
                flat[pre + k] = v
    walk(props)
    wanted = {k: v for k, v in flat.items() if any(s in k.lower() for s in ("engine", "version", "parallel", "ctx", "context", "slots"))}
    say("props: " + json.dumps(wanted)[:600])
except (urllib.error.URLError, OSError, ValueError) as e:
    say(f"props: not read ({e})")

# ---- 2. answers (temperature 0, thinking off)
QUESTIONS = [
    ("What is 17 multiplied by 23? Answer with the number only.", lambda a: "391" in a),
    ("What is the capital city of Australia? Answer with one word.", lambda a: "canberra" in a.lower()),
    ("How many times does the letter r appear in the word strawberry? Answer with the number only.", lambda a: a.strip().rstrip(".") in ("3", "three", "Three")),
    ("Write the word strawberry backwards. Answer with that word only.", lambda a: "yrrebwarts" in a.lower()),
    ("List the first five prime numbers as a JSON array and nothing else.", lambda a: a.replace(" ", "").strip("`json\n") == "[2,3,5,7,11]"),
    ("Write a Python function is_prime(n) that returns True when n is a prime number. Only the code, no explanation.",
     lambda a: "def is_prime" in a),
]
passed = 0
for q, ok in QUESTIONS:
    sec, msg, usage = chat([{"role": "user", "content": q}], max_tokens=300, temperature=0, reasoning_effort="none")
    ans = (msg.get("content") or "").strip()
    good = ok(ans)
    passed += good
    short = ans if len(ans) <= 60 else ans[:57].replace("\n", " ") + "..."
    say(f"answer {'ok ' if good else 'BAD'} {sec:5.2f} s {usage.get('completion_tokens', 0):3d} tok: {short!r}")
say(f"answers: {passed} of {len(QUESTIONS)} right")

# ---- 3. decode alone
STORIES = [
    "Write a story of about 350 words about a lighthouse keeper who finds a message in a bottle.",
    "Write a story of about 350 words about two old friends repairing a boat before a storm.",
]
GEN = dict(temperature=0.7, seed=11, reasoning_effort="none", ignore_eos=True)
for rnd in (1, 2, 3):
    o = stream([{"role": "user", "content": STORIES[0]}], {}, max_tokens=500, **GEN)
    say(f"alone round {rnd}: {o['tok_s']:6.1f} tok/s, {o['toks']} tokens, first token {o['first']:.2f} s")
if not QUICK:
    o = stream([{"role": "user", "content": STORIES[0].replace("350", "1,500")}], {}, max_tokens=2000, **GEN)
    say(f"alone 2,000: {o['tok_s']:6.1f} tok/s, {o['toks']} tokens, first token {o['first']:.2f} s")

# ---- 4. two at once
for rnd in (1, 2, 3):
    outs = [{}, {}]
    bar = threading.Barrier(2)
    ts = [threading.Thread(target=stream, args=([{"role": "user", "content": STORIES[i]}], outs[i], bar),
                           kwargs=dict(max_tokens=500, **GEN)) for i in (0, 1)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    span = max(o["end"] for o in outs) - min(o["t0"] for o in outs)
    say(f"two at once round {rnd}: in all {sum(o['toks'] for o in outs) / span:6.1f} tok/s; each "
        + " ".join(f"{o['tok_s']:.0f}" for o in outs) + "; first token " + " ".join(f"{o['first']:.2f}" for o in outs))

# ---- 5. prompt reading
WORDS = ("river stone garden window morning letter market bridge winter harbor lantern forest valley meadow orchard "
         "village station kitchen library mountain island cottage field road school bakery mill fence path hill cloud "
         "rain wind summer autumn spring evening table chair door street ship sail rope net fish bread apple pear plum "
         "walked carried opened found watched built painted mended counted followed gathered planted read wrote sang").split()


def text_of(words, seed):
    rng = random.Random(seed)
    out, n = [], 0
    while n < words:
        k = rng.randint(8, 16)
        s = " ".join(rng.choice(WORDS) for _ in range(k))
        out.append(s[0].upper() + s[1:] + ".")
        n += k
    return " ".join(out)


def read(words, seed, question):
    doc = f"Notebook {seed}.\n\n" + text_of(words, seed)
    sec, _msg, usage = chat([{"role": "user", "content": doc + "\n\n" + question}], max_tokens=1, temperature=0,
                            reasoning_effort="none")
    pt = usage.get("prompt_tokens") or 0
    cached = (usage.get("prompt_tokens_details") or {}).get("cached_tokens")
    return sec, pt, cached


LENGTHS = [(800, "1k"), (3200, "4k"), (12800, "16k")] + ([] if QUICK else [(51200, "64k")])
for words, name in LENGTHS:
    sec, pt, cached = read(words, 1000 + words, "Which word comes first in this notebook?")
    say(f"read {name:>3}: {pt:6d} prompt tokens in {sec:6.2f} s = {pt / sec:7.0f} tok/s, cached {cached}")
sec, pt, cached = read(12800, 1000 + 12800, "How many sentences does this notebook have, roughly?")
say(f"read 16k again, another question: {pt:6d} prompt tokens in {sec:6.2f} s, cached {cached}")

# ---- 6. thinking
Q = ("A train leaves at 9:40 and arrives at 13:15. A second train leaves at 10:20 and needs 25 minutes less. "
     "When does the second train arrive? End with the time alone on the last line.")
o = stream([{"role": "user", "content": Q}], {}, max_tokens=4000, temperature=0.6, seed=11)
u = o["usage"]
reasoning = (u.get("completion_tokens_details") or {}).get("reasoning_tokens")
sec, msg, u2 = chat([{"role": "user", "content": Q}], max_tokens=4000, temperature=0.6, seed=11)
last = ((msg.get("content") or "").strip().splitlines() or [""])[-1]
say(f"thinking streamed: {o['toks']} tokens (reasoning {reasoning}) at {o['tok_s']:.1f} tok/s, first token {o['first']:.2f} s")
say(f"thinking again (not streamed): {sec:.1f} s, {u2.get('completion_tokens')} tokens, last line {last[:40]!r} "
    f"({'ok' if '13:30' in last or '1:30' in last else 'BAD'})")
say("done")

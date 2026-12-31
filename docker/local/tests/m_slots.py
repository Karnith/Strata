"""Slots test: 1, 2, 3 and 4 requests started together, 500 tokens each (ignore_eos, effort none, temperature 0.7 with a
seed), two rounds. Prints total tok/s (all tokens / first start to last end), each request's tok/s and first token.
    python3 -I m_slots.py BASE_URL ENV_FILE TAG
"""
import json
import sys
import threading
import time
import urllib.request

base, envf, tag = sys.argv[1:4]
key = next(line.split("=", 1)[1].strip().strip('"').strip("'") for line in open(envf, encoding="utf-8") if line.startswith("STRATA_API_KEY="))
PROMPTS = [
    "Write a story of about 350 words about a lighthouse keeper who finds a message in a bottle.",
    "Write a story of about 350 words about two old friends repairing a boat before a storm.",
    "Write a story of about 350 words about a baker in a mountain village during the first snow.",
    "Write a story of about 350 words about a child who maps the streams behind her house.",
]


def one(prompt, out, bar):
    b = {"model": "m", "messages": [{"role": "user", "content": prompt}], "max_tokens": 500, "temperature": 0.7, "seed": 11,
         "stream": True, "stream_options": {"include_usage": True}, "reasoning_effort": "none", "ignore_eos": True}
    r = urllib.request.Request(base + "/v1/chat/completions", data=json.dumps(b).encode(),
                               headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"})
    bar.wait()
    t0 = time.monotonic()
    first, toks = None, 0
    with urllib.request.urlopen(r, timeout=900) as resp:
        for raw in resp:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data: ") or line == "data: [DONE]":
                continue
            ev = json.loads(line[6:])
            if ev.get("usage"):
                toks = ev["usage"].get("completion_tokens") or toks
            for c in ev.get("choices") or []:
                if (c.get("delta") or {}).get("content") and first is None:
                    first = time.monotonic()
    end = time.monotonic()
    out.update(t0=t0, end=end, first=(first or end) - t0, toks=toks, tok_s=toks / max(end - (first or t0), 1e-6))


for rnd in (1, 2):
    for n in (1, 2, 3, 4):
        outs = [{} for _ in range(n)]
        bar = threading.Barrier(n)
        ts = [threading.Thread(target=one, args=(PROMPTS[i], outs[i], bar)) for i in range(n)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        span = max(o["end"] for o in outs) - min(o["t0"] for o in outs)
        total = sum(o["toks"] for o in outs) / span
        print(f"{tag} round {rnd} {n} at once: in all {total:6.1f} tok/s; each " + " ".join(f"{o['tok_s']:.0f}" for o in outs)
              + "; first token " + " ".join(f"{o['first']:.2f}" for o in outs), flush=True)

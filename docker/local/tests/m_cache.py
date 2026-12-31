"""Shared-brief cache test (storyaiapp's pattern with neutral text): one long system brief, different short questions after
it. Serial first (does the second read only its tail?), then three at once with a new tail each (does a batch slot find
the brief another slot or the solo path read?). Prints times and counts only.
    python3 -I m_cache.py BASE_URL ENV_FILE TAG [BRIEF_ITEMS]
"""
import json
import sys
import threading
import time
import urllib.error
import urllib.request

base, envf, tag = sys.argv[1:4]
items = int(sys.argv[4]) if len(sys.argv) > 4 else 900
key = next(line.split("=", 1)[1].strip().strip('"').strip("'") for line in open(envf, encoding="utf-8") if line.startswith("STRATA_API_KEY="))

COLORS = ["red", "blue", "green", "amber", "violet", "grey", "white", "copper"]
TREES = ["oak", "birch", "maple", "pine", "willow", "cedar", "elm", "ash"]
brief = "You keep the records of a fictional county's orchards. The register below lists every orchard.\n\n" + "\n".join(
    f"Orchard {i}: {TREES[i % 8]} trees, gate painted {COLORS[(i * 3) % 8]}, {10 + (i * 7) % 90} rows, planted in year {1900 + (i * 13) % 120}."
    for i in range(items)) + "\n\nAnswer questions about the register in one short sentence."
QUESTIONS = [f"How many rows does orchard {n} have?" for n in (17, 233, 451, 602, 788, 95, 310, 540)]


def ask(q, sess, out, bar=None):
    b = {"model": "m", "messages": [{"role": "system", "content": brief}, {"role": "user", "content": q}], "max_tokens": 24,
         "temperature": 0, "stream": True, "stream_options": {"include_usage": True}, "reasoning_effort": "none",
         "strata_session": sess}
    r = urllib.request.Request(base + "/v1/chat/completions", data=json.dumps(b).encode(),
                               headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"})
    if bar:
        bar.wait()
    t0 = time.monotonic()
    first, usage, timings = None, None, None
    try:
        with urllib.request.urlopen(r, timeout=900) as resp:
            for raw in resp:
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data: ") or line == "data: [DONE]":
                    continue
                ev = json.loads(line[6:])
                usage = ev.get("usage") or usage
                timings = ev.get("timings") or timings
                for c in ev.get("choices") or []:
                    if (c.get("delta") or {}).get("content") and first is None:
                        first = time.monotonic()
    except urllib.error.HTTPError as e:
        out["error"] = f"{e.code} {e.read().decode('utf-8', 'replace')[:160]}"
        return
    end = time.monotonic()
    det = (usage or {}).get("prompt_tokens_details") or {}
    out.update(first=(first or end) - t0, total=end - t0, prompt=(usage or {}).get("prompt_tokens"),
               cached=det.get("cached_tokens"), t_prompt_n=(timings or {}).get("prompt_n"), t_cache_n=(timings or {}).get("cache_n"))


def show(label, o):
    if o.get("error"):
        print(f"{tag} {label}: error {o['error']}", flush=True)
        return
    print(f"{tag} {label}: first token {o['first']:.2f} s, total {o['total']:.2f} s, prompt {o['prompt']}, cached {o['cached']}, "
          f"timings prompt_n {o['t_prompt_n']} cache_n {o['t_cache_n']}", flush=True)


for i, q in enumerate(QUESTIONS[:3]):
    o = {}
    ask(q, f"mc-{tag}:serial", o)
    show(f"serial {i + 1}", o)
    time.sleep(1)
for rnd in range(2):
    outs = [{} for _ in range(3)]
    bar = threading.Barrier(3)
    qs = QUESTIONS[3 + rnd * 2:] + QUESTIONS[:3]
    ts = [threading.Thread(target=ask, args=(qs[i], f"mc-{tag}:par{i}", outs[i], bar)) for i in range(3)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    for i, o in enumerate(outs):
        show(f"three at once, round {rnd + 1}, #{i + 1}", o)
    time.sleep(1)

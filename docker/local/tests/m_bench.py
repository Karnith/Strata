"""Logprobs with batch slots (STRATA_BT_LOGPROBS), written again on 2026-12-31 after the first one was lost with the
scratchpad. Four scenes, temperature 0, effort none, not streamed: "alone t0" and "two t0" (one request, then two started
together) without logprobs, then the same with logprobs and top_logprobs 5. Writes OUT.json for m_lpcheck.py: a list of
{"name", "reqs": [{"text", "tokens", "wall_tok_s", "logprobs": [[token, logprob, [[token, logprob], ...]], ...], "error"}]}.
    python3 -I m_bench.py BASE_URL ENV_FILE TAG OUT.json [MAX_TOKENS]
"""
import json
import sys
import threading
import time
import urllib.error
import urllib.request

base, envf, tag, out = sys.argv[1:5]
max_tokens = int(sys.argv[5]) if len(sys.argv) > 5 else 300
key = next(line.split("=", 1)[1].strip().strip('"').strip("'") for line in open(envf, encoding="utf-8") if line.startswith("STRATA_API_KEY="))
PROMPTS = [
    "Describe, in plain prose of about 250 words, how a lighthouse keeper spends one winter night.",
    "Describe, in plain prose of about 250 words, how two friends repair a fishing boat before a storm.",
]


def one(prompt, lp, res, i, bar):
    b = {"model": "m", "messages": [{"role": "user", "content": prompt}], "max_tokens": max_tokens, "temperature": 0,
         "stream": False, "reasoning_effort": "none"}
    if lp:
        b.update(logprobs=True, top_logprobs=5)
    r = urllib.request.Request(base + "/v1/chat/completions", data=json.dumps(b).encode(),
                               headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"})
    bar.wait()
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(r, timeout=900) as resp:
            body = json.loads(resp.read())
    except urllib.error.HTTPError as e:
        res[i] = {"error": f"{e.code} {e.read().decode('utf-8', 'replace')}"}
        return
    wall = time.monotonic() - t0
    c = body["choices"][0]
    toks = (body.get("usage") or {}).get("completion_tokens") or 0
    entries = ((c.get("logprobs") or {}).get("content")) or []
    res[i] = {"text": (c.get("message") or {}).get("content"), "tokens": toks, "wall_tok_s": toks / wall if wall > 0 else 0,
              "finish": c.get("finish_reason"),
              "logprobs": [[e.get("token"), e.get("logprob"), [[t.get("token"), t.get("logprob")] for t in e.get("top_logprobs") or []]]
                           for e in entries]}


def scene(name, n, lp):
    res = [None] * n
    bar = threading.Barrier(n)
    ths = [threading.Thread(target=one, args=(PROMPTS[i], lp, res, i, bar)) for i in range(n)]
    for t in ths:
        t.start()
    for t in ths:
        t.join()
    for i, r in enumerate(res):
        print(f"{tag} {name} #{i}: " + (f"refused {r['error'][:120]}" if r.get("error") else
              f"{r['tokens']} tokens, {r['wall_tok_s']:.0f} tok/s, {len(r['logprobs'])} logprob entries, {r['finish']}"), flush=True)
    return {"name": name, "reqs": res}


runs = [scene("alone t0", 1, False), scene("alone t0 logprobs", 1, True), scene("two t0", 2, False), scene("two t0 logprobs", 2, True)]
json.dump(runs, open(out, "w", encoding="utf-8"))
print(f"{tag}: written {out}")

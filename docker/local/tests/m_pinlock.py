"""Pins against the conversation cache's places: N different conversations, each pinning its system prompt
(strata_prefix {"messages": 1}), then 6 unpinned conversations asked twice (the second ask reuses only if the first was
parked), then the last 5 pinned conversations asked again. Counts and times only.
    python3 -I m_pinlock.py BASE_URL ENV_FILE TAG [N]
"""
import json
import sys
import time
import urllib.error
import urllib.request

base, envf, tag = sys.argv[1:4]
n_pinned = int(sys.argv[4]) if len(sys.argv) > 4 else 70
key = next(line.split("=", 1)[1].strip().strip('"').strip("'") for line in open(envf, encoding="utf-8") if line.startswith("STRATA_API_KEY="))
COLORS = ["red", "blue", "green", "amber", "violet", "grey", "white", "copper"]
TREES = ["oak", "birch", "maple", "pine", "willow", "cedar", "elm", "ash"]


def system(seed):
    return f"Register {seed}. Answer from it in one word.\n" + "\n".join(
        f"Row {i}: {TREES[(i + seed) % 8]} by the {COLORS[(i * 3 + seed) % 8]} gate, {10 + (i * 7 + seed) % 90} rows, code {seed}-{i}."
        for i in range(60))


def ask(seed, question, pin):
    b = {"model": "m", "messages": [{"role": "system", "content": system(seed)}, {"role": "user", "content": question}],
         "max_tokens": 4, "temperature": 0, "stream": False, "reasoning_effort": "none"}
    if pin:
        b["strata_prefix"] = {"messages": 1}
    r = urllib.request.Request(base + "/v1/chat/completions", data=json.dumps(b).encode(),
                               headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"})
    try:
        with urllib.request.urlopen(r, timeout=600) as resp:
            j = json.loads(resp.read())
    except urllib.error.HTTPError as e:
        return {"error": e.code}
    u = j.get("usage") or {}
    return {"prompt": u.get("prompt_tokens"), "cached": (u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0,
            "prompt_ms": (j.get("timings") or {}).get("prompt_ms")}


t0 = time.monotonic()
first = [ask(1000 + s, "Which gate has row 3?", True) for s in range(n_pinned)]
print(f"{tag}: {n_pinned} pinned conversations in {time.monotonic() - t0:.1f} s; errors {sum(1 for r in first if 'error' in r)}; "
      f"prompt about {first[0].get('prompt')} tokens each")
xs = [ask(5000 + s, "Which gate has row 5?", False) for s in range(6)]
again = [ask(5000 + s, "Which gate has row 7?", False) for s in range(6)]
print(f"{tag}: 6 unpinned asked twice: second ask cached " + ", ".join(str(r.get("cached")) for r in again))
back = [ask(1000 + s, "Which gate has row 9?", True) for s in range(n_pinned - 5, n_pinned)]
print(f"{tag}: last 5 pinned asked again: cached " + ", ".join(str(r.get("cached")) for r in back))
oldest = [ask(1000 + s, "Which gate has row 9?", True) for s in range(3)]
print(f"{tag}: first 3 pinned asked again: cached " + ", ".join(str(r.get("cached")) for r in oldest))

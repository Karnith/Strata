"""Is a sampled request really sampled? (2026-12-31, storyai's question: the narrator repeats itself more on 0.2.48.)
A neutral prompt (no story text) sent N times with storyai's narrator sampling (temperature 0.7, top_p 0.8, top_k 20,
presence_penalty 0.0, streamed) and twice greedy (temperature 0).  If sampling works, the sampled replies part from
the greedy reply within the first words and from each other; if the drafter's accepted tokens were the greedy ones,
the sampled replies would follow the greedy reply for long stretches.
  Variants: thinking off ("reasoning_effort": "none"), thinking on at effort low (the narrator's setting).
  Printed per variant: replies, distinct replies, replies equal to the greedy one, the words each shares with the greedy
  reply from the start (mean, max), the words two sampled replies share from the start (mean), mean reply words.
  M_SAMPLE_SHOW=1 also prints each reply's first 8 words (the prompt is neutral, so the text is too).
    python3 -I m_sample.py BASE_URL ENV_FILE TAG [N]
"""
import json
import os
import sys
import time
import urllib.request

base, envf, tag = sys.argv[1:4]
n = int(sys.argv[4]) if len(sys.argv) > 4 else 8
key = next(line.split("=", 1)[1].strip().strip('"').strip("'") for line in open(envf, encoding="utf-8") if line.startswith("STRATA_API_KEY="))
SHOW = os.environ.get("M_SAMPLE_SHOW") == "1"
MESSAGES = [
    {"role": "system", "content": "You are a careful writer of short fiction. Write plain prose, no headings."},
    {"role": "user", "content": "Continue this scene in about 90 words: The lighthouse keeper climbed the last stairs "
                                "as the storm rolled in from the west, and the lamp had already begun to flicker."},
]
SAMPLED = {"temperature": 0.7, "top_p": 0.8, "top_k": 20, "presence_penalty": 0.0}


def call(sampling, effort, max_tokens):
    b = {"model": "m", "messages": MESSAGES, "max_tokens": max_tokens, "stream": True, "reasoning_effort": effort, **sampling}
    r = urllib.request.Request(base + "/v1/chat/completions", data=json.dumps(b).encode(),
                               headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"})
    text, think, t0 = [], 0, time.monotonic()
    with urllib.request.urlopen(r, timeout=900) as resp:
        for raw in resp:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:") or line == "data: [DONE]":
                continue
            j = json.loads(line[5:])
            for c in j.get("choices") or []:
                d = c.get("delta") or {}
                if d.get("content"):
                    text.append(d["content"])
                if d.get("reasoning_content"):
                    think += 1
    return "".join(text).split(), think, time.monotonic() - t0


def shared(a, b):
    k = 0
    while k < len(a) and k < len(b) and a[k] == b[k]:
        k += 1
    return k


def variant(name, effort, max_tokens):
    greedy = [call({"temperature": 0}, effort, max_tokens) for _ in range(2)]
    g = greedy[0][0]
    runs = [call(SAMPLED, effort, max_tokens) for _ in range(n)]
    words = [w for w, _, _ in runs]
    pairs = [shared(words[i], words[j]) for i in range(n) for j in range(i + 1, n)]
    vs_g = [shared(w, g) for w in words]
    print(f"{name}: greedy twice equal={greedy[0][0] == greedy[1][0]} greedy words={len(g)} | sampled replies={n} "
          f"distinct={len({' '.join(w) for w in words})} equal-to-greedy={sum(w == g for w in words)} "
          f"shared-with-greedy mean={sum(vs_g) / n:.1f} max={max(vs_g)} | shared-pairwise mean={sum(pairs) / max(1, len(pairs)):.1f} "
          f"| mean words={sum(len(w) for w in words) / n:.0f} | think chunks mean={sum(t for _, t, _ in runs) / n:.0f} "
          f"| wall mean={sum(s for _, _, s in runs) / n:.2f} s", flush=True)
    if SHOW:
        print("  greedy: " + " ".join(g[:8]))
        for w in words:
            print("  sample: " + " ".join(w[:8]))


print(f"m_sample {tag}: N={n} sampling={SAMPLED}", flush=True)
variant("thinking off", "none", 200)
variant("thinking low", "low", 1500)

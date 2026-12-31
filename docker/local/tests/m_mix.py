"""Mixed-call cache test: storyai's call shapes with neutral text, one call at a time, several turns.
Each turn: narrator (long system, growing user), storyteller A then B (B extends A), three checks (each its own
short system, a long user) and an exact repeat of the first check, mind (medium system, short user).
Prints per-kind prompt tokens, cached tokens and prompt_ms (from the reply's `timings`), counts only.
    python3 -I m_mix.py BASE_URL ENV_FILE TAG [TURNS]
"""
import json
import sys
import time
import urllib.error
import urllib.request

base, envf, tag = sys.argv[1:4]
turns = int(sys.argv[4]) if len(sys.argv) > 4 else 6
key = next(line.split("=", 1)[1].strip().strip('"').strip("'") for line in open(envf, encoding="utf-8") if line.startswith("STRATA_API_KEY="))

COLORS = ["red", "blue", "green", "amber", "violet", "grey", "white", "copper"]
TREES = ["oak", "birch", "maple", "pine", "willow", "cedar", "elm", "ash"]
TOOLS = ["ladder", "basket", "rake", "cart", "lantern", "rope", "bucket", "spade"]


def filler(label, n, seed):
    return "\n".join(f"{label} {i}: the {TREES[(i + seed) % 8]} row by the {COLORS[(i * 3 + seed) % 8]} gate keeps a "
                     f"{TOOLS[(i * 5 + seed) % 8]}, {10 + (i * 7 + seed) % 90} rows, year {1900 + (i * 13 + seed) % 120}."
                     for i in range(n))


# about 30 tokens per line
NARR_SYS = "You narrate a quiet story about a county's orchards. Rules and setting follow.\n" + filler("Rule", 215, 1)
TELL_SYS = "You tell the story's next beat in two short sentences. Notes follow.\n" + filler("Note", 48, 2)
CHECK_SYS = [f"Checker {k}: you answer yes or no about the facts below. Topic {k}.\n" + filler(f"Check{k}", 38, 3 + k)
             for k in range(3)]
MIND_SYS = "You track what each character believes. Profiles follow.\n" + filler("Profile", 130, 7)
STORY = [filler(f"Scene{t}", 14, 10 + t) for t in range(64)]        # about 400 tokens a turn
FACTS = filler("Fact", 180, 20)                                     # about 5.4k tokens, the same every turn


def call(kind, messages, effort, max_tokens, rows):
    b = {"model": "m", "messages": messages, "max_tokens": max_tokens, "temperature": 0, "stream": False,
         "reasoning_effort": effort}
    r = urllib.request.Request(base + "/v1/chat/completions", data=json.dumps(b).encode(),
                               headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"})
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(r, timeout=900) as resp:
            j = json.loads(resp.read())
    except urllib.error.HTTPError as e:
        rows.append({"kind": kind, "error": e.code})
        print(f"{tag} {kind}: error {e.code}", flush=True)
        return ""
    wall = time.monotonic() - t0
    u = j.get("usage") or {}
    tm = j.get("timings") or {}
    det = u.get("prompt_tokens_details") or {}
    rows.append({"kind": kind, "wall": wall, "prompt": u.get("prompt_tokens"), "cached": det.get("cached_tokens"),
                 "cache_n": tm.get("cache_n"), "prompt_n": tm.get("prompt_n"), "prompt_ms": tm.get("prompt_ms")})
    return ((j.get("choices") or [{}])[0].get("message") or {}).get("content") or ""


def turn(t, rows):
    story = "\n".join(STORY[:t + 1])
    call("narrator", [{"role": "system", "content": NARR_SYS},
                      {"role": "user", "content": f"Story so far:\n{story}\n\nOpen scene {t + 1} in one sentence."}], "low", 40, rows)
    recap = "\n".join(STORY[max(0, t - 7):t + 1])                  # a window of the last scenes: its start moves
    ua = f"Recent scenes:\n{recap}\n\nTell beat {t + 1}."
    a = call("tell_a", [{"role": "system", "content": TELL_SYS}, {"role": "user", "content": ua}], "low", 40, rows)
    call("tell_b", [{"role": "system", "content": TELL_SYS}, {"role": "user", "content": ua},
                    {"role": "assistant", "content": a or "The day went on."}, {"role": "user", "content": "Now the next beat."}],
         "low", 40, rows)
    for k in range(3):
        call(f"check{k}", [{"role": "system", "content": CHECK_SYS[k]},
                           {"role": "user", "content": f"{FACTS}\n\nLatest scene:\n{STORY[t]}\n\nQuestion {k} for turn {t}: is the rule kept?"}],
             "none", 12, rows)
    call("check0_rep", [{"role": "system", "content": CHECK_SYS[0]},
                        {"role": "user", "content": f"{FACTS}\n\nLatest scene:\n{STORY[t]}\n\nQuestion 0 for turn {t}: is the rule kept?"}],
         "none", 12, rows)
    call("mind", [{"role": "system", "content": MIND_SYS},
                  {"role": "user", "content": f"Scene {t}:\n{STORY[t]}\n\nWhat does each character now believe?"}], "medium", 40, rows)


rows = []
t_all = time.monotonic()
for t in range(turns):
    turn(t, rows)
    last = rows[-8:]
    print(f"{tag} turn {t}: " + ", ".join(f"{r['kind']} {r.get('cached')}/{r.get('prompt')}" for r in last), flush=True)
total = time.monotonic() - t_all

print(f"\n{tag} per kind, turns 1+ (turn 0 is cold): calls, prompt tokens, cached, prompt_ms sum, mean wall")
kinds = ["narrator", "tell_a", "tell_b", "check0", "check1", "check2", "check0_rep", "mind"]
tot = {"prompt": 0, "cached": 0, "ms": 0.0, "wall": 0.0}
warm = [r for i, r in enumerate(rows) if i >= 8 and not r.get("error")]
for k in kinds:
    rs = [r for r in warm if r["kind"] == k]
    if not rs:
        continue
    p = sum(r["prompt"] or 0 for r in rs)
    c = sum(r["cached"] or 0 for r in rs)
    ms = sum(r["prompt_ms"] or 0 for r in rs)
    w = sum(r["wall"] for r in rs)
    tot["prompt"] += p; tot["cached"] += c; tot["ms"] += ms; tot["wall"] += w
    print(f"{tag}   {k:11s} {len(rs)} calls, prompt {p}, cached {c} ({100 * c / max(p, 1):.0f}%), prompt_ms {ms:.0f}, wall {w / len(rs):.2f} s")
print(f"{tag}   all        prompt {tot['prompt']}, cached {tot['cached']} ({100 * tot['cached'] / max(tot['prompt'], 1):.0f}%), "
      f"prompt_ms {tot['ms']:.0f}, wall sum {tot['wall']:.1f} s; whole run {total:.1f} s; errors {sum(1 for r in rows if r.get('error'))}")
json.dump(rows, open(f"m_mix_{tag}.json", "w"))

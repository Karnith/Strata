"""The narrator's calls within one turn, as storyai sends them, with neutral text in its shape (6 messages, ~10k tokens
before the last): a streamed first draft; a reserve draft with exactly its messages, sent when the first draft's first
piece arrives (its prompt read, its reply still being written); a retry with the last message lengthened (text added
at its end); a repair (the messages, the draft as the assistant, a user fix request; never pinned); another call with
a different last message. Once without a pin, once with strata_prefix {"messages": 5}; fresh text for each.
    python3 -I m_narr.py BASE_URL ENV_FILE TAG
"""
import json
import sys
import threading
import time
import urllib.error
import urllib.request

base, envf, tag = sys.argv[1:4]
key = next(line.split("=", 1)[1].strip().strip('"').strip("'") for line in open(envf, encoding="utf-8") if line.startswith("STRATA_API_KEY="))
COLORS = ["red", "blue", "green", "amber", "violet", "grey", "white", "copper"]
TREES = ["oak", "birch", "maple", "pine", "willow", "cedar", "elm", "ash"]
TOOLS = ["ladder", "basket", "rake", "cart", "lantern", "rope", "bucket", "spade"]


def filler(label, n, seed):
    return "\n".join(f"{label} {i}: the {TREES[(i + seed) % 8]} row by the {COLORS[(i * 3 + seed) % 8]} gate keeps a "
                     f"{TOOLS[(i * 5 + seed) % 8]}, {10 + (i * 7 + seed) % 90} rows, year {1900 + (i * 13 + seed) % 120}."
                     for i in range(n))


def base_msgs(seed):
    return [{"role": "system", "content": f"Narrator {seed}. Rules follow.\n" + filler("Rule", 215, seed)},
            {"role": "user", "content": "Kept notes:\n" + filler("Note", 50, seed + 1)},
            {"role": "assistant", "content": "Opening:\n" + filler("Open", 33, seed + 2)},
            {"role": "user", "content": "Passages:\n" + filler("Pass", 27, seed + 3)},
            {"role": "assistant", "content": filler("Last", 13, seed + 4)}]


def body(msgs, pin, stream, max_tokens):
    b = {"model": "m", "messages": msgs, "max_tokens": max_tokens, "temperature": 0, "stream": stream, "reasoning_effort": "low"}
    if stream:
        b["stream_options"] = {"include_usage": True}
    if pin:
        b["strata_prefix"] = {"messages": 5}
    return urllib.request.Request(base + "/v1/chat/completions", data=json.dumps(b).encode(),
                                  headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"})


def call(msgs, pin, out):
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(body(msgs, pin, False, 40), timeout=600) as resp:
            j = json.loads(resp.read())
    except urllib.error.HTTPError as e:
        out["error"] = e.code
        return
    u = j.get("usage") or {}
    out.update(prompt=u.get("prompt_tokens"), cached=(u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0,
               prompt_ms=(j.get("timings") or {}).get("prompt_ms"), wall=time.monotonic() - t0,
               text=((j.get("choices") or [{}])[0].get("message") or {}).get("content") or "")


def streamed(msgs, pin, out, first_piece):
    text = []
    with urllib.request.urlopen(body(msgs, pin, True, 400), timeout=600) as resp:
        for raw in resp:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data: ") or line == "data: [DONE]":
                continue
            ev = json.loads(line[6:])
            if ev.get("usage"):
                u = ev["usage"]
                out.update(prompt=u.get("prompt_tokens"), cached=(u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0)
            if ev.get("timings"):
                out["prompt_ms"] = ev["timings"].get("prompt_ms")
            for c in ev.get("choices") or []:
                d = c.get("delta") or {}
                if d.get("content") or d.get("reasoning_content"):
                    first_piece.set()
                text.append(d.get("content") or "")
    out["text"] = "".join(text)
    out.setdefault("prompt_ms", None)


def show(label, o):
    if "error" in o:
        return f"{label} error {o['error']}"
    ms = o.get("prompt_ms")
    return f"{label} {o.get('cached')}/{o.get('prompt')} cached" + (f", read {ms:.0f} ms" if ms is not None else "")


for group, pin, seed in (("no pin", False, 301), ("pin", True, 402)):
    last = "The player's words: walk to the gate. Turn note: keep it quiet."
    m = base_msgs(seed) + [{"role": "user", "content": last}]
    a, b, fp = {}, {}, threading.Event()
    ta = threading.Thread(target=streamed, args=(m, pin, a, fp))
    ta.start()
    fp.wait(120)
    tb = threading.Thread(target=call, args=(m, pin, b))
    tb.start(); tb.join(); ta.join()
    retry, repair, other = {}, {}, {}
    call(base_msgs(seed) + [{"role": "user", "content": last + "\nNotes: the gate is red; the lantern is out."}], pin, retry)
    call(m + [{"role": "assistant", "content": (a.get("text") or "The gate stood still.")[:400]},
              {"role": "user", "content": "Fix the second sentence: make it shorter."}], False, repair)
    call(base_msgs(seed) + [{"role": "user", "content": "Summarise the scene so far in one sentence."}], pin, other)
    print(f"{tag} {group}: " + "; ".join([show("draft", a), show("reserve at first piece", b), show("retry (last lengthened)", retry),
                                         show("repair (appended)", repair), show("other last message", other)]), flush=True)

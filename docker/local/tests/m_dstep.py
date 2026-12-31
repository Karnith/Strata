"""Decode steps beside a long prompt read: one long streamed reply (max 1500, effort none); 3 s in, a fresh ~16k-token
prompt (never seen before: a new seed) is sent beside it. Prints the long reply's longest gaps between chunks and the
read call's first token. Counts and times only.
    python3 -I m_dstep.py BASE_URL ENV_FILE TAG SEED
"""
import json
import sys
import threading
import time
import urllib.request

base, envf, tag, seed = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4])
key = next(line.split("=", 1)[1].strip().strip('"').strip("'") for line in open(envf, encoding="utf-8") if line.startswith("STRATA_API_KEY="))
COLORS = ["red", "blue", "green", "amber", "violet", "grey", "white", "copper"]
TREES = ["oak", "birch", "maple", "pine", "willow", "cedar", "elm", "ash"]
big = "\n".join(f"Entry {i}: the {TREES[(i + seed) % 8]} row by the {COLORS[(i * 3 + seed) % 8]} gate, {10 + (i * 7 + seed) % 90} rows, "
                f"year {1900 + (i * 13 + seed) % 120}, code {seed}-{i}." for i in range(560))


def stream(messages, max_tokens, out):
    b = {"model": "m", "messages": messages, "max_tokens": max_tokens, "temperature": 0, "stream": True, "reasoning_effort": "none"}
    r = urllib.request.Request(base + "/v1/chat/completions", data=json.dumps(b).encode(),
                               headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"})
    t0 = time.monotonic()
    out["t0"] = t0
    stamps = []
    with urllib.request.urlopen(r, timeout=900) as resp:
        for raw in resp:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data: ") or line == "data: [DONE]":
                continue
            ev = json.loads(line[6:])
            for c in ev.get("choices") or []:
                if (c.get("delta") or {}).get("content"):
                    stamps.append(time.monotonic())
            if ev.get("usage"):
                out["usage"] = ev["usage"]
    out["stamps"] = stamps
    out["end"] = time.monotonic()


long_out, read_out = {}, {}
lt = threading.Thread(target=stream, args=([{"role": "user", "content": f"Write a long, plain essay about orchards and their seasons ({seed})."}],
                                           1500, long_out))
lt.start()
time.sleep(3.0)
rt = threading.Thread(target=stream, args=([{"role": "system", "content": "You answer from the register.\n" + big},
                                            {"role": "user", "content": "Which colour is entry 12's gate? One word."}], 8, read_out))
rt.start()
rt.join()
lt.join()
st = long_out["stamps"]
gaps = sorted(((st[i] - st[i - 1], st[i - 1] - long_out["t0"]) for i in range(1, len(st))), reverse=True)
r0 = read_out["t0"] - long_out["t0"]
rfirst = (read_out["stamps"][0] - read_out["t0"]) if read_out.get("stamps") else None
rp = (read_out.get("usage") or {}).get("prompt_tokens")
print(f"{tag}: long reply {len(st)} chunks in {long_out['end'] - long_out['t0']:.1f} s; read call sent at {r0:.1f} s, prompt {rp}, "
      f"first token {rfirst:.2f} s" if rfirst is not None else f"{tag}: read call gave no content")
print(f"{tag}: longest gaps in the long reply: " + ", ".join(f"{g:.2f} s at {at:.1f} s" for g, at in gaps[:4]))
during = [g for g, at in gaps if r0 <= at <= r0 + (rfirst or 0) + 0.5]
print(f"{tag}: gaps while the prompt was read: {len(during)}, sum {sum(during):.2f} s, longest {max(during) if during else 0:.2f} s")

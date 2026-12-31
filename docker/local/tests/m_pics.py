"""Pictures in storyai's call shapes (storyai would send pictures of characters and places so the storyteller and the
narrator stay accurate). Neutral pictures made here (shapes on colour, PNG, no outside images); counts and times only.
  1. narrator with pictures, 5 turns: a long system prompt, then 3 character pictures and 1 place picture at the start of
     the user message, then the story so far (it grows each turn). Turn 3 swaps the place picture for a new one.
  2. the same turns without pictures, so the pictures' own tokens and time show.
  2b. the pictures in a message of their own before the story (the same pictures every turn, as storyai sends the
     world spine, the characters and a map): a checkpoint at that message's end lets the next turn reuse the pictures'
     prompt too, not only their encoding.
  3. a long streamed text reply; 3 s in, a narrator call with 2 pictures never seen before: the reply's longest pause
     while the pictures are read, and that call's first token.
    python3 -I m_pics.py BASE_URL ENV_FILE TAG [SIZE]      SIZE: 512 (square) or WxH, e.g. 3840x2160 (4K, as storyai may send)
Flat shapes compress far better than photos, so a 4K picture here is a small file: the pixels the server decodes and
scales are a photo's, the bytes sent are not.
M_PICS_FILES=GLOB[:GLOB...] (optional): real pictures instead (storyai's own, read in place; never copied, and nothing
but counts, sizes and times is printed). The first three files are the characters, the fourth the first place; the new
place (turn 3) and the two pictures beside the reply stay generated at SIZE, as no real picture may repeat there.
"""
import base64
import glob
import os
import json
import struct
import sys
import threading
import time
import urllib.error
import urllib.request
import zlib

base, envf, tag = sys.argv[1:4]
size_arg = sys.argv[4] if len(sys.argv) > 4 else "512"
W, H = (int(v) for v in size_arg.lower().split("x")) if "x" in size_arg.lower() else (int(size_arg), int(size_arg))
key = next(line.split("=", 1)[1].strip().strip('"').strip("'") for line in open(envf, encoding="utf-8") if line.startswith("STRATA_API_KEY="))

TREES = ["oak", "birch", "maple", "pine", "willow", "cedar", "elm", "ash"]
COLORS = ["red", "blue", "green", "amber", "violet", "grey", "white", "copper"]


def filler(label, n, seed):
    return "\n".join(f"{label} {i}: the {TREES[(i + seed) % 8]} row by the {COLORS[(i * 3 + seed) % 8]} gate, "
                     f"{10 + (i * 7 + seed) % 90} rows, year {1900 + (i * 13 + seed) % 120}." for i in range(n))


NARR_SYS = "You narrate a quiet story about a county's orchards. Rules and setting follow.\n" + filler("Rule", 215, 1)
STORY = [filler(f"Scene{t}", 14, 10 + t) for t in range(16)]


def png(seed: int) -> str:
    """A W x H picture: a background and five shapes, all from `seed` (a data URL). Each row is filled run by run."""
    w, h = W, H
    bg = ((seed * 67) % 200 + 30, (seed * 131) % 200 + 30, (seed * 197) % 200 + 30)
    shapes = []
    for k in range(5):
        v = seed * 7919 + k * 104729
        shapes.append((v % w, (v // 7) % h, 30 + (v // 13) % (w // 4), ((v // 3) % 256, (v // 5) % 256, (v // 11) % 256), k % 2))
    rows = []
    background = bytes(bg) * w
    for y in range(h):
        row = bytearray(background)
        for cx, cy, r, col, square in shapes:      # later shapes paint over earlier ones, as before
            dy = abs(y - cy)
            if square:
                if dy >= r:
                    continue
                x0, x1 = cx - r + 1, cx + r      # abs(x - cx) < r
            else:
                if dy * dy >= r * r:
                    continue
                half = r * r - dy * dy           # (x - cx)^2 < half
                k = int(half ** 0.5)
                while k * k >= half:
                    k -= 1
                while (k + 1) * (k + 1) < half:
                    k += 1
                x0, x1 = cx - k, cx + k + 1
            x0, x1 = max(0, x0), min(w, x1)
            if x0 < x1:
                row[3 * x0:3 * x1] = bytes(col) * (x1 - x0)
        rows.append(b"\x00" + bytes(row))
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    data = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + \
        chunk(b"IDAT", zlib.compress(b"".join(rows), 6)) + chunk(b"IEND", b"")
    return "data:image/png;base64," + base64.b64encode(data).decode()


def img(url):
    return {"type": "image_url", "image_url": {"url": url}}


def call(messages, max_tokens=40, stream=False, out=None):
    b = {"model": "m", "messages": messages, "max_tokens": max_tokens, "temperature": 0, "stream": stream,
         "reasoning_effort": "low" if not stream else "none"}
    if stream:
        b["stream_options"] = {"include_usage": True}
    r = urllib.request.Request(base + "/v1/chat/completions", data=json.dumps(b).encode(),
                               headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"})
    t0 = time.monotonic()
    res = {"t0": t0, "stamps": []}
    try:
        with urllib.request.urlopen(r, timeout=900) as resp:
            if not stream:
                j = json.loads(resp.read())
                u, tm = j.get("usage") or {}, j.get("timings") or {}
                res.update(wall=time.monotonic() - t0, prompt=u.get("prompt_tokens"),
                           cached=(u.get("prompt_tokens_details") or {}).get("cached_tokens"), prompt_ms=tm.get("prompt_ms"))
            else:
                for raw in resp:
                    line = raw.decode("utf-8", "replace").strip()
                    if not line.startswith("data: ") or line == "data: [DONE]":
                        continue
                    ev = json.loads(line[6:])
                    for c in ev.get("choices") or []:
                        if (c.get("delta") or {}).get("content"):
                            res["stamps"].append(time.monotonic())
                    if ev.get("usage"):
                        res["prompt"] = ev["usage"].get("prompt_tokens")
                res["end"] = time.monotonic()
    except urllib.error.HTTPError as e:
        res["error"] = f"{e.code} {e.read().decode('utf-8', 'replace')[:160]}"
    if out is not None:
        out.update(res)
    return res


def narr(t, place, chars, story_turn):
    story = "\n".join(STORY[:story_turn + 1])
    parts = [{"type": "text", "text": "Characters:"}] + [img(c) for c in chars] + \
            [{"type": "text", "text": "Place:"}, img(place),
             {"type": "text", "text": f"Story so far:\n{story}\n\nOpen scene {t + 1} in one sentence."}]
    return [{"role": "system", "content": NARR_SYS}, {"role": "user", "content": parts}]


def narr_own(t, place, chars, story_turn):
    story = "\n".join(STORY[:story_turn + 1])
    pics = [{"type": "text", "text": "Reference pictures. Characters:"}] + [img(c) for c in chars] + \
           [{"type": "text", "text": "Place:"}, img(place)]
    return [{"role": "system", "content": NARR_SYS}, {"role": "user", "content": pics},
            {"role": "user", "content": f"Story so far:\n{story}\n\nOpen scene {t + 1} in one sentence."}]


def narr_text(t, story_turn):
    story = "\n".join(STORY[:story_turn + 1])
    return [{"role": "system", "content": NARR_SYS},
            {"role": "user", "content": f"Characters: three.\nPlace: one.\nStory so far:\n{story}\n\nOpen scene {t + 1} in one sentence."}]


def show(label, r):
    if r.get("error"):
        print(f"{tag} {label}: refused {r['error']}", flush=True)
    else:
        print(f"{tag} {label}: prompt {r.get('prompt')}, cached {r.get('cached')}, read {r.get('prompt_ms') or 0:.0f} ms, "
              f"wall {r.get('wall', 0):.2f} s", flush=True)


def from_file(path):
    data = open(path, "rb").read()
    kind = "png" if data[:8] == b"\x89PNG\r\n\x1a\n" else "webp" if data[8:12] == b"WEBP" else "jpeg"
    return f"data:image/{kind};base64," + base64.b64encode(data).decode(), len(data)


t_make = time.monotonic()
chars = [png(s) for s in (1, 2, 3)]
places = [png(11), png(12)]
fresh = [png(21), png(22)]
print(f"{tag}: {W}x{H} pictures made in {time.monotonic() - t_make:.1f} s", flush=True)
files = [f for g in os.environ.get("M_PICS_FILES", "").split(":") if g for f in sorted(glob.glob(g))]
if files:
    real = [from_file(f) for f in files[:4]]
    chars[:min(3, len(real))] = [u for u, _ in real[:3]]
    if len(real) > 3:
        places[0] = real[3][0]
    print(f"{tag}: {len(real)} real pictures ({', '.join(f'{n / 1048576:.1f} MB' for _, n in real)}) as "
          f"{min(3, len(real))} characters{' and the first place' if len(real) > 3 else ''}", flush=True)

for t in range(5):
    show(f"narrator+pictures turn {t}{' (new place picture)' if t == 3 else ''}", call(narr(t, places[1 if t >= 3 else 0], chars, t)))
for t in range(5):
    show(f"narrator text-only turn {t}", call(narr_text(t, t)))
for t in range(5):
    show(f"narrator pictures in own message turn {t}{' (new place picture)' if t == 3 else ''}",
         call(narr_own(t, places[1 if t >= 3 else 0], chars, t + 5)))

long_out, read_out = {}, {}
long_msgs = [{"role": "user", "content": "Write a long, calm story of about 1,200 words about a river ferry over one day."}]
th = threading.Thread(target=call, args=(long_msgs, 1500, True, long_out))
th.start()
time.sleep(3.0)
call(narr(9, fresh[1], [fresh[0]], 9), 40, True, read_out)
th.join()
if long_out.get("error") or read_out.get("error"):
    print(f"{tag} beside a reply: refused {long_out.get('error') or read_out.get('error')}")
else:
    st = long_out["stamps"]
    gaps = sorted(((st[i] - st[i - 1], st[i - 1] - long_out["t0"]) for i in range(1, len(st))), reverse=True)
    first = (read_out["stamps"][0] - read_out["t0"]) if read_out["stamps"] else None
    print(f"{tag} beside a reply: reply {len(st)} pieces in {long_out['end'] - long_out['t0']:.1f} s; picture call sent at "
          f"{read_out['t0'] - long_out['t0']:.1f} s, prompt {read_out.get('prompt')}, first token "
          + (f"{first:.2f} s" if first is not None else "none"))
    print(f"{tag} beside a reply: longest pauses " + ", ".join(f"{g:.2f} s at {at:.1f} s" for g, at in gaps[:4]))

"""strata_value_probs in batch slots (neutral prompts): one long plain request keeps a slot busy while two structured
requests with strata_value_probs run beside it. Prints, per structured request, the HTTP result, the values and each
value's logprob and allowed options; and the time.
    python3 -I m_vp.py BASE_URL ENV_FILE"""
import json
import sys
import threading
import time
import urllib.error
import urllib.request

base, envf = sys.argv[1:3]
key = next(line.split("=", 1)[1].strip().strip('"').strip("'") for line in open(envf, encoding="utf-8") if line.startswith("STRATA_API_KEY="))
SCHEMA = {"type": "object", "additionalProperties": False, "required": ["weather", "indoors", "mood"],
          "properties": {"weather": {"enum": ["sunny", "rainy", "snowy"]}, "indoors": {"type": "boolean"},
                         "mood": {"enum": ["calm", "tense", "cheerful"]}}}
SCENES = ["A baker in a mountain village watches the first snow fall while kneading dough by the warm oven.",
          "Two old friends repair a boat on the beach as dark clouds gather and the wind rises."]


def post(body, out):
    req = urllib.request.Request(base + "/v1/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"})
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=900) as r:
            out["resp"] = json.loads(r.read())
    except urllib.error.HTTPError as e:
        out["error"] = f"{e.code} {e.read().decode('utf-8', 'replace')[:200]}"
    except OSError as e:
        out["error"] = f"no connection: {e}"[:200]
    out["s"] = time.monotonic() - t0


long_out, vp_outs = {}, [{} for _ in SCENES]
long_body = {"model": "m", "messages": [{"role": "user", "content": "Write a story of about 350 words about a lighthouse keeper."}],
             "max_tokens": 500, "temperature": 0, "reasoning_effort": "none", "ignore_eos": True}
th = [threading.Thread(target=post, args=(long_body, long_out))]
th[0].start()
time.sleep(1.5)                                   # the long one is in its slot
for scene, out in zip(SCENES, vp_outs):
    body = {"model": "m", "temperature": 0, "max_tokens": 200, "reasoning_effort": "none", "strata_value_probs": True,
            "messages": [{"role": "system", "content": "Answer about the scene in JSON."},
                         {"role": "user", "content": f"Scene: {scene}\nWhat is the weather, is the main action indoors, and what is the mood?"}],
            "response_format": {"type": "json_schema", "json_schema": {"name": "scene", "schema": SCHEMA, "strict": True}}}
    th.append(threading.Thread(target=post, args=(body, out)))
    th[-1].start()
for t in th:
    t.join()
print(f"long plain request: {'error ' + long_out['error'] if long_out.get('error') else 'ok'} in {long_out['s']:.1f} s")
for i, out in enumerate(vp_outs):
    if out.get("error"):
        print(f"structured #{i}: {out['error']}")
        continue
    ch = out["resp"]["choices"][0]
    vp = ch.get("strata_value_probs") or {}
    print(f"structured #{i}: {out['s']:.1f} s, answer {ch['message']['content']}, {len(vp)} value entries")
    for path, e in vp.items():
        allowed = ", ".join(f"{a['token']!r} {a['logprob']:.3f}" for a in e.get("allowed_top_logprobs") or [])
        print(f"    {path}: {e.get('value')!r} token {e.get('token')!r} logprob {e.get('logprob'):.4f}; allowed: {allowed}")

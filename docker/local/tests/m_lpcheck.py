"""Check the logprobs of an m_bench.py run (temperature 0): every token must be its own row's top pick, so its logprob
equals the first top_logprob and the token is that entry's. A wrong window row (an off-by-one in the BT lines) breaks
this at once. Also: one entry per token, the texts with and without logprobs, and (optional) a second run's values.
    python m_lpcheck.py RUN.json [OTHER.json]"""
import json
import sys

run = json.load(open(sys.argv[1], encoding="utf-8"))
other = json.load(open(sys.argv[2], encoding="utf-8")) if len(sys.argv) > 2 else None
by = {}
for sc in run:
    by.setdefault(sc["name"], sc)
plain = {i: r.get("text") for i, r in enumerate(by.get("two t0", {}).get("reqs", []))}
alone_plain = (by.get("alone t0", {}).get("reqs") or [{}])[0].get("text")
for name in ("alone t0 logprobs", "two t0 logprobs"):
    sc = by.get(name)
    if not sc:
        continue
    for i, r in enumerate(sc["reqs"]):
        if r.get("error"):
            print(f"{name} #{i}: refused {r['error'][:100]}")
            continue
        lps = r.get("logprobs") or []
        bad_top = bad_tok = 0
        worst = 0.0
        for tok, lp, tops in lps:
            if not tops:
                bad_top += 1
                continue
            d = abs(lp - tops[0][1])
            worst = max(worst, d)
            if d > 1e-4:
                bad_top += 1
            if tok != tops[0][0]:
                bad_tok += 1
        ref = alone_plain if name.startswith("alone") else plain.get(i)
        same = "same text as without logprobs" if ref == r.get("text") else "TEXT DIFFERS from the run without logprobs"
        print(f"{name} #{i}: {len(lps)} entries for {r.get('tokens')} tokens; not the top pick: {bad_tok}; logprob != top: "
              f"{bad_top} (largest gap {worst:.2e}); {same}; {r.get('wall_tok_s') or 0:.0f} tok/s")
        if other:
            o = next((s for s in other if s["name"] == name), None)
            if o and i < len(o["reqs"]) and o["reqs"][i].get("logprobs"):
                ol = o["reqs"][i]["logprobs"]
                n = 0
                gaps = []
                for (t1, l1, _), (t2, l2, _) in zip(lps, ol):
                    if t1 != t2:
                        break
                    n += 1
                    gaps.append(abs(l1 - l2))
                gaps.sort()
                if gaps:
                    print(f"    vs other run: same tokens for {n}; logprob gap median {gaps[len(gaps) // 2]:.4f}, "
                          f"95th {gaps[int(len(gaps) * 0.95)]:.4f}, max {gaps[-1]:.4f}")

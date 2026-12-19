"""Summarize matched real-source workloads at 128K and 200K capacity."""
import json
import statistics
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parent


def read(name):
    return json.loads((ROOT / name).read_text(encoding="utf-8-sig"))


def dist(values):
    return {"median": statistics.median(values), "min": min(values), "max": max(values)}


def points(report):
    assert not report.get("error"), report.get("error")
    rows = [r for r in report["rows"] if r["mode"] == "fresh"]
    assert all(r["cached_tokens"] == 0 and r["generated_tokens"] == 512 for r in rows)
    result = []
    for target in sorted({r["target"] for r in rows}):
        group = [r for r in rows if r["target"] == target]
        assert len(group) == 3
        result.append({
            "prompt_target": target,
            "actual_prompt_tokens": dist([r["prompt_tokens"] for r in group]),
            "prefill_tok_s": dist([r["timings"]["prompt_per_second"] for r in group]),
            "decode_tok_s": dist([r["timings"]["predicted_per_second"] for r in group]),
            "first_answer_s": dist([r["client_first_answer_s"] for r in group]),
            "total_s": dist([r["client_total_s"] for r in group]),
            "expert_hit_rate": dist([r["engine_extra"]["hit_rate"] for r in group]),
        })
    return result


def main():
    baseline = read("context-128k-capacity-baseline.json")
    candidate = read("context-200k-capacity-speed.json")
    lookups = read("context-200k-lookups.json")
    hardware = read("hardware.json")
    allocations = read("expert-cache-allocations.json")
    final_state = read("final-state.json")
    assert baseline["context"] == 131072 and candidate["context"] == 204800
    assert len(baseline["rows"]) == 7 and len(candidate["rows"]) == 13
    for key in ("model", "engine", "task", "temperature", "reasoning_effort", "output_cap", "source_manifest"):
        assert baseline[key] == candidate[key], f"Unmatched {key}"
    bargs, cargs = list(baseline["engine_args"]), list(candidate["engine_args"])
    position = bargs.index("--max-context") + 1
    bargs[position] = cargs[position]
    assert bargs == cargs, "Engine settings changed beyond context capacity"
    before, after = points(baseline), points(candidate)
    changes = []
    for b in before:
        a = next(p for p in after if p["prompt_target"] == b["prompt_target"])
        changes.append({"prompt_target": b["prompt_target"],
                        "decode_change_percent": round(100 * (a["decode_tok_s"]["median"] /
                                                              b["decode_tok_s"]["median"] - 1), 2),
                        "prefill_change_percent": round(100 * (a["prefill_tok_s"]["median"] /
                                                               b["prefill_tok_s"]["median"] - 1), 2)})
    lookup_rows = [r for r in lookups["rows"] if r["mode"] == "fresh"]
    repeated_rows = [r for r in lookups["rows"] if r["mode"] == "repeated"]
    assert len(lookup_rows) == 2 and not lookups.get("error")
    assert len(repeated_rows) == 2
    summary = {"hardware": hardware, "model": candidate["model"], "engine": candidate["engine"],
               "baseline_capacity": baseline["context"], "tested_capacity": candidate["context"],
               "baseline": before, "candidate": after, "matched_capacity_changes": changes,
               "source_lookups": [{"prompt_tokens": r["prompt_tokens"],
                                   "passed": r["quality_check"]["passed"],
                                   "answer": r["answer"]} for r in lookup_rows],
               "reused_prefix": [{"prompt_tokens": r["prompt_tokens"],
                                  "cached_tokens": r["cached_tokens"],
                                  "first_answer_s": r["client_first_answer_s"],
                                  "quality_passed": r["quality_check"]["passed"]} for r in repeated_rows],
               "expert_cache_allocations": allocations,
               "baseline_initial_machine": baseline["initial_machine_snapshot"],
               "candidate_initial_machine": candidate["initial_machine_snapshot"],
               "final_machine": final_state['machine'], "final_server_state": final_state}
    (ROOT / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10,
                         "axes.spines.top": False, "axes.spines.right": False,
                         "axes.grid": True, "grid.alpha": .18})
    fig, axes = plt.subplots(1, 3, figsize=(14, 4.5), constrained_layout=True)
    for ax, metric, title, unit in (
        (axes[0], "prefill_tok_s", "Fresh prompt processing", "Tokens per second"),
        (axes[1], "decode_tok_s", "Generation speed", "Tokens per second"),
        (axes[2], "first_answer_s", "Time to first answer text", "Seconds"),
    ):
        for data, label, color in ((before, "128K capacity", "#94a3b8"),
                                   (after, "200K capacity", "#2563eb")):
            y = [p[metric]["median"] for p in data]
            errors = [[p[metric]["median"] - p[metric]["min"] for p in data],
                      [p[metric]["max"] - p[metric]["median"] for p in data]]
            ax.errorbar([p["prompt_target"] / 1024 for p in data], y, yerr=errors,
                        fmt="o-", capsize=4, color=color, label=label)
        ax.set(title=title, xlabel="Prompt length (K = 1,024 tokens)", ylabel=unit)
        ax.set_ylim(bottom=0)
    axes[0].legend(fontsize=9)
    fig.suptitle("RTX 4090 / IQ3_XXS / INT8 KV / matched real source, thinking off, 512 output tokens", fontsize=12)
    fig.savefig(ROOT / "context-200k-performance.png", dpi=160)
    fig.savefig(ROOT / "context-200k-performance.svg")
    plt.close(fig)

    lines = ["# Local 200K context test", "",
             f"{hardware['gpu']}, {hardware['cpu']}, {hardware['installed_ram_gib']} GiB installed RAM. "
             "WSL configured for 56 GB; Linux exposes about 54.9 GiB. NVIDIA driver "
             + hardware['nvidia_driver'] + ".",
             f"Strata {candidate['engine']}, {candidate['model']}, INT8 KV, resident experts, MTP/spec 4.", "",
             "## Method", "",
             "A fresh 128K-capacity baseline was collected immediately before raising capacity to 204,800. "
             "Both workloads use the same source-file manifest and review instructions, temperature zero, "
             "thinking disabled, and exactly 512 generated tokens. Three fresh trials per prompt length. "
             "Every measured prompt reported zero cached tokens. UUIDs at the prompt start force a fresh read. "
             "A 32-token warm-up preceded each sweep; earlier trials can include additional expert/kernel warm-up. "
             "Error bars and table ranges span the three trials, not confidence intervals. Prompt labels are "
             "nominal targets; the raw API counts, which can differ slightly from local tokenization, are recorded "
             "in each row and summarized separately.", "",
             "The 512-token output cap intentionally ends these reviews early; their content is not a completed "
             "coding-quality evaluation. Separate source lookup requests check three exact defaults near the "
             "beginning, middle, and end of 160K and 196K real-source prompts.", "",
             "## Measurements", "",
             "| Capacity | Prompt | Prefill tok/s | Generation tok/s (median, range) | First answer text | Expert cache hit |",
             "| --- | --- | ---: | ---: | ---: | ---: |"]
    for capacity, data in ((128, before), (200, after)):
        for p in data:
            d = p["decode_tok_s"]
            lines.append(f"| {capacity}K | {p['prompt_target']//1024}K | {p['prefill_tok_s']['median']:,.1f} | "
                         f"{d['median']:.1f} ({d['min']:.1f}–{d['max']:.1f}) | "
                         f"{p['first_answer_s']['median']:.2f} s | {p['expert_hit_rate']['median']*100:.1f}% |")
    lines += ["", "## Change in capacity at matching prompt lengths", ""]
    lines.append(f"Native startup logs: GPU expert cache changed from "
                 f"{allocations['before']['gpu_expert_cache_gib']:.2f} GiB "
                 f"({allocations['before']['gpu_expert_slots']:,} slots) to "
                 f"{allocations['after']['gpu_expert_cache_gib']:.2f} GiB "
                 f"({allocations['after']['gpu_expert_slots']:,} slots). Total GPU allocation remained "
                 "about 23,356 MiB at idle; the larger KV reservation displaced expert cache.")
    lines.append("")
    for change in changes:
        lines.append(f"- {change['prompt_target']//1024}K prompt: generation "
                     f"{change['decode_change_percent']:+.2f}%; prefill {change['prefill_change_percent']:+.2f}%.")
    lines += ["", "## Source lookup results", ""]
    for r in summary["source_lookups"]:
        lines.append(f"- {r['prompt_tokens']:,} input tokens: {'PASS' if r['passed'] else 'FAIL'} "
                     "for all three requested source defaults.")
    lines += ["", "The same lookup requests were repeated over new HTTP connections to check prefix reuse:", ""]
    for r in summary["reused_prefix"]:
        lines.append(f"- {r['prompt_tokens']:,} input tokens: {r['cached_tokens']:,} reused; "
                     f"first answer text in {r['first_answer_s']:.3f} s; "
                     f"lookup {'PASS' if r['quality_passed'] else 'FAIL'}.")
    ram = final_state['machine']['ram']
    memory = final_state['memory_kib']
    lines += ["", "## Final memory check", "",
              f"After all requests: {ram['used_gib']:.1f} / {ram['total_gib']:.1f} GiB Linux RAM used; "
              f"{memory['MemAvailable'] / 1024**2:.1f} GiB available; "
              f"{(memory['SwapTotal'] - memory['SwapFree']) / 1024**2:.1f} GiB swap used. "
              "The model was loaded with no requests in flight. These readings are not peak measurements.",
              "", "## Limits and resulting configuration", "",
              "These tests measure short greedy generation at long contexts, not a full 32K or 64K response, "
              "high-effort reasoning, sampled output at temperature 1.0, or unattended multi-hour operation. "
              "Passing six exact lookups does not establish general coding accuracy. Memory snapshots are "
              "point-in-time readings, not peaks. The earlier 128K tests with medium thinking and 4,096 output "
              "tokens use another workload; compare this matched baseline when judging the capacity change.", "",
              "The saved server configuration and Compose context are 204,800. Its previous settings were "
              "backed up as `/data/config/strata-iq3_xxs.json.before-200k.bak`. Thinking, sampling, authentication, "
              "network, and model settings were preserved. Claude Code's client compaction settings are separate.", "",
              "## TurboQuant", "",
              "No TurboQuant, PolarQuant, or QJL implementation was found in the repository's source or docs. "
              "The tested container uses grouped INT8 KV storage. Optional Q4_0 uses a Walsh-Hadamard rotation "
              "and ggml's block quantizer; K8V4 uses INT8 keys and Q4_0 values. Those are distinct from "
              "[TurboQuant](https://research.google/blog/turboquant-redefining-ai-efficiency-with-extreme-compression/). "
              "IQ3_XXS is the model-weight format, separate from KV-cache storage.", "",
              "![Context comparison](context-200k-performance.png)", ""]
    (ROOT / "README.md").write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps({"matched_capacity_changes": changes,
                      "generation_medians": [p['decode_tok_s']['median'] for p in after],
                      "source_lookup_passed": sum(r['passed'] for r in summary['source_lookups'])}))


if __name__ == "__main__":
    main()

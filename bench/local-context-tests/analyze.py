"""Summarize and plot the completed local context/coding benchmarks."""
import json
import statistics
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt


ROOT = Path(__file__).resolve().parent


def read(name):
    return json.loads((ROOT / name).read_text(encoding="utf-8-sig"))


def main():
    review = read("real-code-review-speed.json")
    lookups = read("real-code-lookups.json")
    long = read("real-code-long-generation-focused.json")
    initial = read("real-code-long-generation-initial.json")
    hardware = read("hardware.json")
    checks = read("generated-code-checks-focused.json")
    initial_checks = read("generated-code-checks-initial.json")
    baseline = json.loads((ROOT.parents[1] / ".context-speed.json").read_text(encoding="utf-8-sig"))
    rows = [r for r in review["rows"] if r["mode"] == "fresh"]
    assert len(rows) == 9 and not review.get("error")
    assert all(r["cached_tokens"] <= 128 for r in rows)
    points = []
    for target in sorted({r["target"] for r in rows}):
        group = [r for r in rows if r["target"] == target]
        assert len(group) == 3
        def dist(values):
            return {"median": statistics.median(values), "min": min(values), "max": max(values)}
        points.append({"prompt_target": target,
                       "prefill_tok_s": dist([r["timings"]["prompt_per_second"] for r in group]),
                       "decode_tok_s": dist([r["timings"]["predicted_per_second"] for r in group]),
                       "first_generated_s": dist([r["client_first_token_s"] for r in group]),
                       "first_answer_s": dist([r["client_first_answer_s"] for r in group
                                              if r["client_first_answer_s"] is not None]),
                       "total_s": dist([r["client_total_s"] for r in group]),
                       "output_tokens": [r["generated_tokens"] for r in group],
                       "expert_hit_rate": dist([r["engine_extra"]["hit_rate"] for r in group])})
    lookup_rows = [r for r in lookups["rows"] if r["mode"] == "fresh"]
    long_rows = [r for r in long["rows"] if r["mode"] == "fresh"]
    assert len(long_rows) == 1 and not long.get("error")
    sustained = long_rows[0]
    initial_row = next(r for r in initial["rows"] if r["mode"] == "fresh")
    summary = {"hardware": hardware, "model": review["model"], "engine": review["engine"],
               "context": review["context"], "source_files_available": len(review["source_manifest"]),
               "real_review": points,
               "source_lookups": {"passed": sum(r["quality_check"]["passed"] for r in lookup_rows),
                                  "total": len(lookup_rows), "questions_per_request": 3},
               "sustained": {k: sustained.get(k) for k in ("prompt_tokens", "generated_tokens", "finish_reason",
                              "client_first_token_s", "client_first_answer_s", "client_total_s",
                              "timings", "engine_extra", "stream_windows")},
               "generated_code_checks": checks,
               "initial_coding_attempt": {
                   "generated_tokens": initial_row["generated_tokens"],
                   "finish_reason": initial_row["finish_reason"],
                   "decode_tok_s": initial_row["timings"]["predicted_per_second"],
                   "checks": initial_checks}}
    (ROOT / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10, "axes.spines.top": False,
                         "axes.spines.right": False, "axes.grid": True, "grid.alpha": .18})
    fig, axes = plt.subplots(1, 3, figsize=(15, 4.6), constrained_layout=True)
    bx = [int(k) / 1024 for k in baseline["summary"]]
    for ax, metric, title in ((axes[0], "prefill_tok_s", "Fresh prompt processing"),
                              (axes[1], "decode_tok_s", "Generation speed")):
        ax.plot(bx, [v[metric]["median"] for v in baseline["summary"].values()],
                "o--", color="#94a3b8", label="Synthetic / thinking off / 512 output")
        x = [p["prompt_target"] / 1024 for p in points]
        y = [p[metric]["median"] for p in points]
        errors = [[p[metric]["median"] - p[metric]["min"] for p in points],
                  [p[metric]["max"] - p[metric]["median"] for p in points]]
        ax.errorbar(x, y, yerr=errors, fmt="o-", color="#2563eb", capsize=4,
                    label="Real source / medium thinking / 4,096 output")
        ax.set(title=title, xlabel="Prompt length (K = 1,024 tokens)", ylabel="Tokens per second")
        ax.set_ylim(bottom=0)
    windows = sustained["stream_windows"]["windows"]
    axes[2].plot([w["active_context_estimate"] / 1024 for w in windows],
                 [w["tok_s_estimate"] for w in windows], "o-", color="#0f766e")
    axes[2].set(title="Within the sustained response", xlabel="Active context estimate (K tokens)",
                ylabel="Stream-estimated tokens per second")
    axes[2].set_ylim(bottom=0)
    axes[0].legend(loc="lower right", fontsize=7)
    fig.suptitle("RTX 4090 / IQ3_XXS / Strata " + str(review["engine"]) + " / fixed 128K capacity", fontsize=14)
    fig.savefig(ROOT / "context-performance.png", dpi=160)
    fig.savefig(ROOT / "context-performance.svg")
    plt.close(fig)

    lines = ["# Local real-code context test", "",
             f"Measured on {hardware['gpu']}, {hardware['cpu']}, {hardware['installed_ram_gib']} GiB installed RAM; "
             "Podman WSL2 exposed about 49 GiB. NVIDIA driver " + hardware['nvidia_driver'] + ".",
             f"Strata {review['engine']}, {review['model']}, 131,072-token capacity, INT8 KV, resident experts, MTP enabled.", "",
             "## Three real-source review trials per prompt length", "",
             "Medium reasoning, temperature zero, 4,096-token output cap, no substantial prompt-prefix reuse. "
             "Source is the public repository snapshot baked into the image. File names, hashes, and actual excerpt "
             "lengths are recorded in the raw results. Prompts use mixed excerpts, not every complete file.", "",
             "| Prompt | Prefill tok/s (median) | Generation tok/s (median, range) | First generated token | First answer text |",
             "| --- | ---: | ---: | ---: | ---: |"]
    for p in points:
        d = p['decode_tok_s']
        lines.append(f"| {p['prompt_target']//1024}K | {p['prefill_tok_s']['median']:,.1f} | "
                     f"{d['median']:.1f} ({d['min']:.1f}–{d['max']:.1f}) | "
                     f"{p['first_generated_s']['median']:.2f} s | {p['first_answer_s']['median']:.2f} s |")
    lines += ["", "## Lookup and sustained-generation checks", "",
              f"The source-default lookup passed {summary['source_lookups']['passed']} of {len(lookup_rows)} requests, "
              "each asking three exact values near the beginning, middle, and end of its prompt. "
              "This is a narrow source lookup check, not a general coding-quality score.", "",
              f"The first coding attempt stopped after {initial_row['generated_tokens']:,} tokens. "
              "It produced imports and repeated source-file comments without the requested functions or tests. "
              "All 101 independent contract checks failed because the functions were absent. "
              "The follow-up retained the same interfaces and 100-test requirement, and explicitly required "
              "implementation first with no source-file inventory. Both prompts and outputs are preserved.", "",
              f"The sustained request used {sustained['prompt_tokens']:,} prompt tokens, a 64,000-token output cap, "
              f"thinking off, and generated {sustained['generated_tokens']:,} tokens. Finish reason: "
              f"{sustained['finish_reason']}. API-reported generation throughput: "
              f"{sustained['timings']['predicted_per_second']:.1f} tok/s; total client time: "
              f"{sustained['client_total_s']:.2f} s.", "",
              "Stream-window rates in the plot are estimates from tokenized text and SSE arrival times. "
              "They exclude prefill but can vary with text, draft acceptance, and chunk delivery. "
              "The plotted summary uses the API's whole-response timings. The native log reported "
              "145.3 tok/s and 254 s for this request; the API reported 150.0 tok/s and the client measured "
              "246.4 s. Those counters use different timing boundaries. Repetitive output and accepted drafts "
              "can raise throughput without improving code quality.", "",
              "The generated code was checked in a separate offline container with no model/data mounts, a read-only "
              "root, a temporary filesystem, and CPU/memory/time limits. Raw code and check results are preserved. "
              "No generated code was applied to Strata.", "",
              f"Follow-up check results: syntax valid = {checks.get('syntax_valid')}; "
              f"literal test headers = {checks.get('literal_test_headers', checks.get('declared_test_methods'))}. "
              + (f"The module ended inside a string: {checks.get('syntax_error')}. "
                 "No generated tests or independent contract checks could run. "
                 if not checks.get('syntax_valid') else
                 f"Its test runner executed {checks.get('generated_tests', {}).get('ran')} tests "
                 f"with exit code {checks.get('generated_tests', {}).get('returncode')}; "
                 f"independent contract checks passed {checks.get('independent_checks', {}).get('passed')} "
                 f"of {checks.get('independent_checks', {}).get('total')}. ")
              + "See the raw check JSON for failures; generated code was not repaired before assessment.", "",
              "## Limits", "",
              "Only one GPU, this quantization and configuration, and three review trials at each length were tested. "
              "The synthetic baseline used different text, thinking settings, and output length, so differences cannot "
              "be attributed to context alone. Reviews may hit their output cap. The sustained request is one coding task. "
              "No requirement to consume the entire 64,000-token cap was imposed; an early stop does not measure "
              "performance for a full 64,000-token response. Memory snapshots are not peak measurements. "
              "The 32K-versus-128K startup reservation cost was not tested.", "",
              "![Performance plot](context-performance.png)", ""]
    (ROOT / "README.md").write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps({"review_decode_medians": [p['decode_tok_s']['median'] for p in points],
                      "lookup_passed": summary['source_lookups']['passed'],
                      "long_output_tokens": sustained['generated_tokens'],
                      "long_decode_tok_s": sustained['timings']['predicted_per_second'],
                      "independent_passed": checks.get('independent_checks', {}).get('passed'),
                      "independent_total": checks.get('independent_checks', {}).get('total')}))


if __name__ == "__main__":
    main()

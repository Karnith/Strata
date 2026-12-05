# Local 200K context test

NVIDIA GeForce RTX 4090, 13th Gen Intel(R) Core(TM) i9-13900KF, 63.79 GiB installed RAM. WSL configured for 56 GB; Linux exposes about 54.9 GiB. NVIDIA driver 581.80.
Strata 0.1.41, qwen3.8-flash-next-iq3_xxs, INT8 KV, resident experts, MTP/spec 4.

## Method

A fresh 128K-capacity baseline was collected immediately before raising capacity to 204,800. Both workloads use the same source-file manifest and review instructions, temperature zero, thinking disabled, and exactly 512 generated tokens. Three fresh trials per prompt length. Every measured prompt reported zero cached tokens. UUIDs at the prompt start force a fresh read. A 32-token warm-up preceded each sweep; earlier trials can include additional expert/kernel warm-up. Error bars and table ranges span the three trials, not confidence intervals. Prompt labels are nominal targets; the raw API counts, which can differ slightly from local tokenization, are recorded in each row and summarized separately.

The 512-token output cap intentionally ends these reviews early; their content is not a completed coding-quality evaluation. Separate source lookup requests check three exact defaults near the beginning, middle, and end of 160K and 196K real-source prompts.

## Measurements

| Capacity | Prompt | Prefill tok/s | Generation tok/s (median, range) | First answer text | Expert cache hit |
| --- | --- | ---: | ---: | ---: | ---: |
| 128K | 16K | 1,984.0 | 112.6 (106.8–115.1) | 8.28 s | 92.0% |
| 128K | 112K | 2,181.3 | 105.6 (105.5–108.8) | 52.66 s | 91.7% |
| 200K | 16K | 1,733.1 | 112.2 (107.4–117.8) | 9.48 s | 90.9% |
| 200K | 112K | 2,105.2 | 103.3 (99.4–105.9) | 54.56 s | 90.2% |
| 200K | 160K | 2,084.6 | 96.3 (91.7–100.0) | 78.75 s | 90.5% |
| 200K | 196K | 2,047.2 | 96.6 (91.5–100.6) | 98.21 s | 90.3% |

## Change in capacity at matching prompt lengths

Native startup logs: GPU expert cache changed from 14.93 GiB (9,215 slots) to 13.85 GiB (8,556 slots). Total GPU allocation remained about 23,356 MiB at idle; the larger KV reservation displaced expert cache.

- 16K prompt: generation -0.36%; prefill -12.65%.
- 112K prompt: generation -2.18%; prefill -3.49%.

## Source lookup results

- 163,924 input tokens: PASS for all three requested source defaults.
- 200,788 input tokens: PASS for all three requested source defaults.

The same lookup requests were repeated over new HTTP connections to check prefix reuse:

- 163,924 input tokens: 163,917 reused; first answer text in 0.140 s; lookup PASS.
- 200,788 input tokens: 200,781 reused; first answer text in 0.158 s; lookup PASS.

## Final memory check

After all requests: 38.2 / 54.9 GiB Linux RAM used; 16.7 GiB available; 0.0 GiB swap used. The model was loaded with no requests in flight. These readings are not peak measurements.

## Limits and resulting configuration

These tests measure short greedy generation at long contexts, not a full 32K or 64K response, high-effort reasoning, sampled output at temperature 1.0, or unattended multi-hour operation. Passing six exact lookups does not establish general coding accuracy. Memory snapshots are point-in-time readings, not peaks. The earlier 128K tests with medium thinking and 4,096 output tokens use another workload; compare this matched baseline when judging the capacity change.

The saved server configuration and Compose context are 204,800. Its previous settings were backed up as `/data/config/strata-iq3_xxs.json.before-200k.bak`. Thinking, sampling, authentication, network, and model settings were preserved. Claude Code's client compaction settings are separate.

## TurboQuant

No TurboQuant, PolarQuant, or QJL implementation was found in the repository's source or docs. The tested container uses grouped INT8 KV storage. Optional Q4_0 uses a Walsh-Hadamard rotation and ggml's block quantizer; K8V4 uses INT8 keys and Q4_0 values. Those are distinct from [TurboQuant](https://research.google/blog/turboquant-redefining-ai-efficiency-with-extreme-compression/). IQ3_XXS is the model-weight format, separate from KV-cache storage.

![Context comparison](context-200k-performance.png)

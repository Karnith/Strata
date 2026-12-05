# Local real-code context test

Measured on NVIDIA GeForce RTX 4090, 13th Gen Intel(R) Core(TM) i9-13900KF, 63.79 GiB installed RAM; Podman WSL2 exposed about 49 GiB. NVIDIA driver 581.80.
Strata 0.1.41, qwen3.8-flash-next-iq3_xxs, 131,072-token capacity, INT8 KV, resident experts, MTP enabled.

## Three real-source review trials per prompt length

Medium reasoning, temperature zero, 4,096-token output cap, no substantial prompt-prefix reuse. Source is the public repository snapshot baked into the image. File names, hashes, and actual excerpt lengths are recorded in the raw results. Prompts use mixed excerpts, not every complete file.

| Prompt | Prefill tok/s (median) | Generation tok/s (median, range) | First generated token | First answer text |
| --- | ---: | ---: | ---: | ---: |
| 16K | 1,943.1 | 106.6 (105.2–111.1) | 8.46 s | 15.66 s |
| 64K | 2,137.1 | 101.9 (101.6–106.4) | 30.72 s | 41.02 s |
| 112K | 2,170.2 | 102.3 (99.8–103.0) | 52.93 s | 62.89 s |

## Lookup and sustained-generation checks

The source-default lookup passed 3 of 3 requests, each asking three exact values near the beginning, middle, and end of its prompt. This is a narrow source lookup check, not a general coding-quality score.

The first coding attempt stopped after 2,871 tokens. It produced imports and repeated source-file comments without the requested functions or tests. All 101 independent contract checks failed because the functions were absent. The follow-up retained the same interfaces and 100-test requirement, and explicitly required implementation first with no source-file inventory. Both prompts and outputs are preserved.

The sustained request used 65,536 prompt tokens, a 64,000-token output cap, thinking off, and generated 32,218 tokens. Finish reason: stop. API-reported generation throughput: 150.0 tok/s; total client time: 246.41 s.

Stream-window rates in the plot are estimates from tokenized text and SSE arrival times. They exclude prefill but can vary with text, draft acceptance, and chunk delivery. The plotted summary uses the API's whole-response timings. The native log reported 145.3 tok/s and 254 s for this request; the API reported 150.0 tok/s and the client measured 246.4 s. Those counters use different timing boundaries. Repetitive output and accepted drafts can raise throughput without improving code quality.

The generated code was checked in a separate offline container with no model/data mounts, a read-only root, a temporary filesystem, and CPU/memory/time limits. Raw code and check results are preserved. No generated code was applied to Strata.

Follow-up check results: syntax valid = False; literal test headers = 249. The module ended inside a string: unterminated string literal (detected at line 1373) (<unknown>, line 1373). No generated tests or independent contract checks could run. See the raw check JSON for failures; generated code was not repaired before assessment.

## Limits

Only one GPU, this quantization and configuration, and three review trials at each length were tested. The synthetic baseline used different text, thinking settings, and output length, so differences cannot be attributed to context alone. Reviews may hit their output cap. The sustained request is one coding task. No requirement to consume the entire 64,000-token cap was imposed; an early stop does not measure performance for a full 64,000-token response. Memory snapshots are not peak measurements. The 32K-versus-128K startup reservation cost was not tested.

![Performance plot](context-performance.png)

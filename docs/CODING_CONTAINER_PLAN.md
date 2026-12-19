# A coding container on Qwen4: the plan

Written 2026-12-08, on branch `sync-0.2.29` (Strata 0.2.29, the fork's Qwen4 engine 0.1.78-local). **Nothing here is
built or measured yet.** Every number below says where it comes from; "estimate" means worked out, not measured.

## The goal

A second Qwen4-35B-A3B container for coding, to replace Flash-Next (`strata_latest`: IQ3_XXS, 2 slots of 204,800,
`resident-experts=on`). It should keep **every expert on the card**, move the conversation memory to RAM once it
grows long, and answer **two requests at once**. storyaiapp's container (`strata_qwen4`) stays as it is.

## What we know

- **The card.** RTX 4090. The engine finds 22,912 MiB free at start (p23's start line). The display runs on the
  GTX 970, so nothing else uses the 4090.
- **The RAM.** WSL gets 52 GB of the PC's 63.8 GiB (`.wslconfig`), and the Podman VM sees 50 GiB.
- **The fork's engine (`strata-q4-lite`) with Balanced comes close but does not get there.**
  - Balanced's experts are 18.2 GiB. p23 holds 17,362 of 18,640 MiB on the card (92.2%) with 3 slots of 49,152.
  - One slot instead of three would free about 1 GiB: two slots' recurrent state (193 MiB each) and the drafter's
    300 MiB per extra slot. That is still about 0.3 GiB short (estimate).
  - Turning the MTP drafter off frees about 1.4 GiB, but the drafter is worth more than the last 8% of experts.
  - Compact (8.0 GiB of experts) fits with room to spare. It is the smallest build; this repo has no quality figure
    for it.
  - This engine has **no `--kv-resident`**. Its conversation memory always lives on the card and takes its room from
    the experts (`q4_kv_elastic.hpp`). Adding that would be engine work.
- **Strata's main engine (`strata`) runs the GGUF builds.** It keeps an expert cache on the card and has
  `--kv-resident N`: each slot keeps its newest N tokens on the card and the rest in pinned RAM. Control already
  knows the files (`qwen4_family.GGUF_QUANTS`).

  | Build | Card memory with every expert | Room left of 22.9 GiB | Quality vs BF16 (golden probe) | Shard 1 |
  |---|---|---|---|---|
  | ISTA-DASLab GSQ-RCO-IQ3_S (3.5 bits) | about 16.3 GiB + 0.7 drafter (estimate, from the IQ3_XXS figure) | about 6 GiB | not measured | 16.6 GB |
  | ISTA-DASLab GSQ-RCO-IQ3_XXS (3.25 bits) | 15.2 GiB + 0.7 drafter (measured on an R9700) | about 7 GiB | not measured | 15.5 GB |
  | Unsloth UD-IQ3_XXS | experts 13.2 GiB (measured on a community RTX 4090); Control's floor 16 GiB | about 6-7 GiB | top-1 96.4%, KL 0.034 | 17.2 GB |
  | Unsloth UD-IQ4_XS | about 20 GiB with the drafter (Control's floor; estimate) | about 2-3 GiB | top-1 97.1%, KL 0.021 | 20.5 GB |
  | Unsloth UD-Q4_K_XL | does not fit (floor 22 GiB) | - | top-1 97.7%, KL 0.015 | 24.7 GB |

- **The speed to expect.** A community RTX 4090 ran UD-IQ3_XXS on the main engine with every expert on the card
  (`docs/bench-results/2026-12-04-community-rtx-4090-qwen4-35b-a3b-iq3-xxs-iq3xxs`): one slot, 32K, fp16 K/V,
  257.5 tok/s writing, 4,806 tok/s reading a 4K prompt, 5,403 tok/s reading 16K. Balanced on p23 writes about
  252 tok/s on this card.
- **What `--kv-resident` costs.** Upstream's note (`qwen4_family.py`, near `kv_resident_args`): at 32K with
  `--kv-resident 16384`, reading was 17% slower (2,719 to 2,243 tok/s). So Control turns it on only from 64K up.
  With every expert on the card it may not be needed at moderate lengths: two slots of 200K hold about 4.1 GiB of
  int8 K/V (10,560 bytes a token, `QWEN4_35B.md`), which fits beside GSQ-RCO-IQ3_S (estimate).
- **Upstream's multi-user runs** (`QWEN4_35B.md` sections 7 and 8; 3 V100 16 GB cards, layer split, the main engine,
  conversation memory in RAM, every expert on the cards): 8 users writing at 38-54 tok/s each, 232-266 tok/s
  together. That was a hand-written run config, not a Control setup.

## The choice

1. **GSQ-RCO-IQ3_S** first. The project recommends ISTA-DASLab first, and it leaves about 6 GiB of the card for the
   slots and the drafter.
2. **UD-IQ4_XS** if GSQ-RCO's quality disappoints: the best measured quality that fits, but tight.
3. **UD-IQ3_XXS** or **GSQ-RCO-IQ3_XXS** if the card runs short.

## Open questions (answer these before building)

1. **Two slots.** Control offers several slots only for the `.strata` builds on the fork's engine
   (`qwen4_family.parallel_offered`), so a GGUF build gets one. The main engine itself takes `--batch N`.
   Find out how to pass it through the container (the run config's `args`, `STRATA_SET`, or the server's
   `"parallel"` key) without Control rewriting it.
2. **A drafter per slot.** The main engine drafts for every slot (`--batch-mtp`, and DFlash2 "per-slot drafting
   under `--batch N`", `QWEN4_35B.md` section 13). Check that it runs on this card. Its gain elsewhere was mixed
   (`BATCHING.md`): +15% (2 RTX 3080, experts not all on the cards), +31-39% (RTX PRO 5000, one card, 2-4
   clients), -22% (2 R9700, every expert on the cards).
3. **The fork's server features on the main engine.** Constrained answers, keep_tools, error text, the thinking's
   report and the format position live in the server. Some were written against the fork engine's protocol:
   value_probs reads LP values from its BT lines. Run the same card checks as the 0.2.29 sync.
4. **The model files.** Shard 2 (the PLE table) is the same file for every GGUF build. Compare its SHA-256 with
   the `.strata` install's `Qwen4-35B-A3B-PLE-Q8_0.gguf` (21.76 GB) before downloading it again.
5. **RAM.** The fork's engine locks the PLE table in RAM (20.3 GiB). Check what the main engine does with it. Then
   add each slot's pinned K/V and the conversation cache. Upstream's rule is to keep pinned memory under 75% of
   RAM (`BATCHING.md`), about 37.5 GiB here.
6. **One card.** Only one of `strata_latest`, `strata_qwen4` and the coding container can run at a time.
7. **Coding quality against Flash-Next.** Not measured. GSQ-RCO's golden probe is not measured either.

## The steps, when we start

Each container start or stop is asked for first, as always. `strata_latest` is not touched unless asked, and two
containers never share the card.

1. **The plan only.** Run `strata launch --plan` for the build in a throwaway container. It shows the engine, the
   arguments, the context and the downloads, and uses no card.
2. **A compose file** (`docker-compose.qwen4-code.yml`):
   - the fork's image (`localhost/strata-qwen4:0.2.29-fork`);
   - its own container name, port (8091) and data volume;
   - `MODEL` the build, `CONTEXT` 204800 (Flash-Next's), `DRAFTING` mtp, `VISION` off;
   - the update feed off (`STRATA_UPDATE_FEED`), as p21 taught: an engine update must not replace the pinned one.
3. **First start with one slot.** Check the engine log: every expert on the card, the drafter loaded, and
   `--kv-resident` as Control resolved it.
4. **Two slots**, the way question 1 found.
5. **Measure,** the same day, against Balanced on p23 and Flash-Next where the card allows:
   - writing speed alone, and two at once;
   - a 45K-token read beside a writer;
   - an agent session's cache reuse (`tools/strata_bench.py --long` has one);
   - reading and writing at 100K and 200K;
   - temperature-0 answers to a fixed set of coding prompts, compared side by side.
6. **Decide:** keep it, change the build, or drop it.

## Targets (not measurements)

- Every expert on the card with 2 slots of 200K.
- Alone: about 250 tok/s (the community 4090's 257). Two at once: at least 100 tok/s each, which is what the fork's
  engine gives each of two requests today.
- Reading: at least 4,000 tok/s up to 64K.

## Later: longer contexts

From the analysis of 2026-12-08, for when 1M per slot comes back up:

- Qwen4-35B-A3B was trained on 1,048,576 positions and needs no rope scaling (`QWEN4_35B.md`: a fact planted in a
  1,035,830-token prompt was found, on 3 V100s). Control allows 1M on the `.strata` builds with engine 0.1.75 or newer.
- On the fork's engine each token of context takes about 10.9 KiB of card memory from the experts. About 17 GiB is
  shared by experts and K/V on this card, so two full 1M slots (21.8 GiB) cannot fit. One full slot would leave
  about a third of the experts on the card (estimate).
- On the main engine with `--kv-resident`, a full 1M slot pins about 10.3 GiB of RAM. Two would pin about 21 GiB
  beside the PLE table: too much for this PC's 52 GB unless the table is read from the drive.
- Per-slot drafting on the fork's engine is a separate question: `STORY_ENGINE_PLAN.md`, "Drafting beside other
  requests on Qwen4".

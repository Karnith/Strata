# Strata for the story engine: what it ran into, and the plan

Written 2026-12-05, on branch `local-qwen4-35b` (Strata 0.2.28, engine 0.1.74, Qwen4 engine 0.1.75.1).

This plan adds what the story engine (storyaiapp) needs to Strata, starting with slot picking. It is built from
storyaiapp's own records: research notes R-001 to R-034, the session log, the issues, `ARCHITECTURE.md` and its
model client code. The numbers below were measured there, on an RTX 4090 with Qwen3.8-Flash-Next IQ3_XXS
(Strata 0.1.59.1, two slots), unless a line says otherwise. Strata has changed a great deal since (0.2.28 here), and
some of these may already be fixed upstream; phase 0 measures which still happen.

## Rules for every change

- **Off unless asked.** A request without the new fields is served exactly as upstream serves it. Each feature
  lives in its own module, with small hooks into upstream files, so upstream updates merge with few conflicts.
  This is also what upstream's `CONTRIBUTING.md` asks, so any feature can be offered back as a pull request.
- **A hint, never state.** storyaiapp's architecture says: "Models are stateless here. Every call carries
  everything it needs." A session or a pin may make a request faster. It must never change the answer, and a
  request whose slot or cache is gone must still be answered in full.
- **Both engines.** A server feature works for Flash-Next (the Strata engine) and for Qwen4's `.strata` builds
  (the `strata-q4-lite` engine), or says clearly which one it is for.
- **Measured, before and after.** The same replay, the same day, the same image except for the change. Record
  what it ran on. No claim without a measurement.

## What the story engine ran into

| # | Problem | Measured | Cause | Today's workaround |
|---|---|---|---|---|
| 1 | Another request takes the story's slot, and the story is read again cold | R-007, R-010: 0 of about 23,000 tokens reused; 17 to 33 s | `pick_slot` gives a request the slot whose held tokens match its start, else an empty one, else the one used longest ago. An unrelated request can land on the story's slot. | The background update absorbs the one cold read a turn; runners kept off the story's slot |
| 2 | Calls at different reasoning efforts share no cached tokens | R-009: the mind's call read cold on 5 to 8 of 8 turns | The chat template writes the effort at the very top of the prompt | `effort_position: "end"` on Flash-Next. **Qwen4 refuses it:** its template must stay exact (`server.py` 3864) |
| 3 | Only one pinned prefix per engine | R-006 | `strata_prefix` pins one checkpoint per engine | One player at a time; release 2 has no answer yet |
| 4 | A story too large to set aside | R-007, R-015: "skip parking (snapshot 878 MiB exceeds available budget)" | The conversation cache budget was sized from free RAM | `conversation-cache-mib=1024` on Flash-Next. **Qwen4's engine ignores the flag** |
| 5 | On Qwen4, `strata_prefix` and `strata_checkpoint` do nothing | Read from the code | The server sends `pin=` and `ckpt=0` to the Strata engine only. Qwen4's engine reuses a slot's cache only when the new prompt extends what the slot holds | None |
| 6 | On Qwen4, `logprobs` is refused with a 400 | Read from the code | Not in Qwen4's engine yet | None. storyaiapp's body check (`[checks] way = "probabilities"`, 22 of 23 slips caught, R-014) and lettered decisions would fail |
| 7 | User-facing calls wait behind background work and time out | R-011: an entrance queued past the client's 60 s; R-020, R-021: three minds on two slots, her mind timed out (180 s), a turn failed after 246 s | Waiting requests are served in arrival order | One cast mind a turn (`most_a_turn`), retries within her attempts |
| 8 | Two requests at once run at about half speed each | R-001: two at once take 70% of the time of two in turn; R-010, R-012: no sooner in practice; R-015: 621 s against 758 s | Together they leave the single fast path and lose speculative decoding. On Qwen4, MTP drafts only while one slot is active | `alongside = false`: one at a time |
| 9 | The server stalls when the card is nearly full | R-012: 406 MiB free, the watchdog stopped the engine twice; a single request stalled 558 s | VRAM nearly full; no experts page-locked after a reload | `vram-reserve-mib=1300` on Flash-Next |
| 10 | 502 when an answer reaches its token cap | R-014: a looping structured answer ran to the 4,000-token cap; the rooms piece (3,300+ tokens) failed twice | A cut structured answer is not a valid one | Smaller pieces, one call a place |
| 11 | Tools and a structured answer can't be combined | R-014 | `server.py`: "structured response_format with tools/MCP is not supported" | Separate calls |
| 12 | Slow after a restart or a long idle | R-001: hours at 7 to 12 tokens/s; R-009: a cold prompt at 7 to 38 tokens/s, warm 80 to 130; R-010: 164 s against 43 s | The expert cache is cold | Warm-up turn before runs |
| 13 | Rare stalls inside Strata | R-031: a missed wake-up; R-013: 502s at turns 22, 50, 84 | Upstream bugs | Retries |

Also learned, with no change needed: Strata applies a hidden presence penalty of 1.5 when reasoning is off
(storyaiapp now sends every sampling value); thinking budgets are hard caps (on Qwen4 the server enforces them by
stopping the engine and sending a wrap-up pass, not yet measured there); every `top_k` the profile uses (20, 40)
is under Qwen4's cap of 64.

Request sizes (issue 057, R-027): her mind about 25,000 tokens, flat with the 20-turn window; the
changes-and-feelings call 11,100 on average and 16,000 at most; the kept notes up to 12,900; the narrator about
7,500.

## The plan

### Phase 0: the baseline (no code)

1. Start the Qwen4 container (`docker-compose.qwen4.yml`) and confirm Balanced runs with 3 slots.
2. A Qwen4 profile for storyaiapp, `profiles/strata-qwen4/`: a copy of `strata-qwen` with Qwen4's model name and
   `[checks] way = "structured"` until phase 3, so no call is refused, and `[provider.sessions]` (phase 1b). It is
   chosen with the environment: `STORYAI_PROFILE` (the profile folder), `STORYAI_MODEL_URL`
   (`http://10.89.4.1:8090/v1`), `STORYAI_MODEL_NAME` (`qwen4-35b-a3b-balanced`; it must equal the profile's
   `model`, or the profile is refused) and `STORYAI_MODEL_KEY` (the same key as strata_latest's).
3. Run R-027's replay (turns 60 to 69 of the board's play) on Qwen4 and record, per call: time to the first
   word, cached tokens (`usage.prompt_tokens_details.cached_tokens`), time waiting for a slot, failures; and per
   turn: the turn's time and slips. These are the numbers every later phase is compared with.

Measured so far (2026-12-05, RTX 4090, from WSL, one token out, thinking off, a new prompt each time):

| Server | Prompt | Read in | Tokens/s |
|---|---|---|---|
| Qwen4 Balanced, 3 slots, chunk 256 | 16,820 | 5.8 s | 2,890 |
| Qwen4 Balanced, 3 slots, chunk 256 | 25,427 / 25,423 | 9.1 / 10.1 s | 2,790 / 2,510 |
| Qwen4 Balanced, 3 slots, chunk 256 | 41,846 | 18.2 s | 2,300 |
| Flash-Next IQ3_XXS, 2 slots (strata_latest's log, its own progress lines) | 21,196 to 23,493 | 15 to 21 s | 1,100 to 1,450 |
| Flash-Next, the same, cache reused | 21,544 (31 new) | about 2 s | |

Qwen4 reads a cold prompt about twice as fast; Flash-Next's lead is that it seldom reads one cold. The engine chose
the 256-token chunk itself (the model does not leave 1.5 GB of the card free; a bigger chunk costs experts on the
card). Upstream measured 1,024 at about 45 % faster reading on a 4090; `--chunk` sets it. Try 512 and 1,024 here,
against answer speed.

### Phase 1: slot choice (server only)

Answers problems 1, 2 (on Qwen4) and part of 3. No engine change: the server already chooses the slot and tells
the engine which one to use, for both engines.

Phase 1 has two parts: the server choosing better on its own, which any client gets with no change, and request
fields for clients that can send them. storyaiapp now sends one (see 1b), so it can use both.

**1a. The server chooses better on its own** (a server setting, off unless turned on):

- **A match must be usable.** `_slot_prefix` (`server.py`) counts a slot as a match up to the last message boundary
  (`<|im_start|>`) its held tokens agree on, because the Strata engine keeps a turn checkpoint there. Qwen4's engine
  keeps none: it resumes only when the held tokens are a whole prefix of the prompt, so such a slot is read from 0 and
  what it held is lost. On Qwen4, only a whole-prefix match counts, until phase 4 gives its engine turn checkpoints.
- **Give up the conversation that is cheapest to lose.** Upstream already does part of this since storyaiapp's
  measurements (0.1.59.1): when nothing matches, `pick_slot` takes an empty slot, then one holding fewer than
  `SIDE_REQUEST_MIN` (2,048) tokens, then the one used longest ago (#6463). Phase 0 shows whether that is enough;
  if not, the fewest tokens held among slots idle for a while, so a side call does not evict a 25,000-token story.
- **Each kind of call keeps to its own slot.** An automatic session made from how a request begins. storyaiapp's
  jobs begin differently (`play/layout.py`): the mind's and the kept notes' calls share a prefix that starts with
  the scene and the frame (`"{scene}\n\n{frame}"`), the narrator's starts with its fixed desk text and then the
  scene, the decision interface and the graph's calls have their own system messages. On Qwen4 the effort sentence
  comes before all of it, so the effort level is part of the key, and each slot keeps one effort (problem 2).
  What the key is made of (the effort, the system message, its first tokens) is chosen from phase 0's traces: if the
  scene changes from turn to turn, a key from the whole system message would not hold.
- **A trace line per request** (no story text, only counts and hashes): the slot chosen and why, the tokens held
  and reused, the prompt's length, the effort, a hash of how it begins, the wait for a slot. Built first, since
  phase 0 and every later measurement read it.
  - **Built (2026-12-05), off unless asked:** `STRATA_SLOT_TRACE=1` (in the container:
    `STRATA_SLOT_TRACE=1 docker-compose -f docker-compose.qwen4.yml up -d`). The code is
    `terminal/serve/slot_trace.py`. Each finished request writes one line in the server's log (in the container,
    `/data/state/strata/runtime/launch-docker.server.log`), for example:
    `[strata] trace: id=… slot=1 why=prefix held=24812 match=24790 prompt=25034 reused=24790 wait_ctl=0.00
    wait_slot=0.00 first=1.42 out=212 finish=stop effort=low head=3f9a12c0 head1k=91bd02aa session=p1:story
    priority=-`.
  - `why` is one of: `session` (its session's own slot), `prefix` (the slot held at least 64 tokens of the
    prompt's start), `empty`, `other`, `coalesced` (read ahead with another request) or `solo`.
  - `head` and `head1k` hash the first 64 and 1,024 tokens, so they show how a prompt begins, never what it says.
  - **Checked:** the unit tests, and the lines the server's own fake-engine tests print (the slot and the solo
    path). Not yet checked on the container.
- **Measured** with storyaiapp unchanged: phase 0's replay with the setting off, then on.

**1b. Request fields**, for clients that can send them:

- **`strata_session`** (a string, on `/v1/chat/completions` and `/v1/messages`): requests with the same session go
  to the same slot, for example one per job: `<playthrough>:mind`, `:narrator`.
- **storyaiapp already sends it** (2026-12-05, uncommitted there): `models/sessions.py` sends
  `"<playthrough>:<group>"`, and the group comes from the step making the call, by the profile's
  `[provider.sessions]`. Only `strata-qwen4` has one: `story` (her mind, `notes`, `chapter`; all begin with
  `layout.story_messages`), `narrator`, and `side` for the rest (the default; the cast thinks beside her mind, so it
  can't share her slot). Strata 0.2.28 reads only the request keys it knows, so until this phase the field does
  nothing. Calls outside any playthrough (the `storyai` command's tools) send the group alone.
- **Built (2026-12-05): `strata_session`.** `terminal/serve/slot_sessions.py`, hooked into `pick_slot` and its five
  callers in `server.py`; tests in `terminal/serve/test_slot_sessions.py`. The rules:
  - A session's slot is free: its request takes it. Its slot is busy (its own earlier request still runs): it waits
    up to `STRATA_SESSION_WAIT_S` (5 s), then takes another slot, and the session moves there.
  - A request of a new session, or of none: a free slot no live session holds, chosen as upstream chooses. When
    every free slot is held, the one whose session was used longest ago, and that session loses it. (The plan had
    "at least one slot always open": dropped, since storyaiapp's three groups fill three slots and a request of no
    session can still take the oldest.)
  - A session is live while its slot is busy or was used in the last `STRATA_SESSION_IDLE_S` (900 s).
  - A bad name (not 1 to 128 visible ASCII characters) is a 400 before anything is sent, on all three APIs.
  - Until a request names a session, nothing changes: the choice is upstream's (a test compares 3,000 random steps).
  - `/metrics` shows each slot's session once sessions are on. The log says when a session gets or changes its slot.
  - Not covered: Inkling-2-Mini's own solo route.
- **On Qwen4 the single request is slot 0.** `strata-q4-lite` runs a request that is alone as `GEN` on slot 0's
  conversation, the only place its MTP drafter works. Two things follow, both handled when sessions are on:
  - A request alone goes the solo way only when slot 0 is a slot it may take. A session living in slot 1 or 2 is
    read there by `BGEN` instead of overwriting slot 0. The price: no MTP drafts in slots 1 and 2.
  - Upstream does not record what a solo request leaves in slot 0 on this engine (only on Inkling), so after every
    solo request the server's idea of slot 0 is wrong. The fork records it, as for Inkling. (An upstream bug on
    Qwen4 with `--parallel`; worth reporting.)
- **Checked on the container (2026-12-05, Balanced, 3 slots, from WSL):** a bad name got a 400; story, side and
  narrator took slots 0, 1 and 2, side and narrator read in their own slots; story came back to slot 0; a request of
  no session with all three held took the oldest session's slot (side's); a second playthrough's story took a free
  slot and left the first's alone; two requests of one session at once: the second waited 5 s for the slot, then
  moved. A 1,492-token answer in slot 2 (no drafts) took about 15 s, about 100 tokens/s, against 160 to 190 on the
  solo path earlier (rough: the two requests overlapped for part of it).
- **Reuse on Qwen4 comes with phase 4.** The published engine reuses a slot only for a prompt that extends what it
  holds (the prompt and its answer). storyaiapp's next call never does: its prompts are the story so far plus a new
  question, not the last answer. So without phase 4's checkpoints (`STRATA_Q4_SLOT_CKPT`) the sessions keep each
  kind of call in its slot but read no fewer tokens. On Flash-Next they help at once (prefix pin, turn checkpoints
  and the conversation cache).
- **`strata_slot`** (a number, go to that slot): not built. Only needed if a session must own slot 0 (the drafter)
  on Qwen4; phase 0 shows whether that matters.
- **Measured next:** phase 0's replay with and without sessions.

### Phase 2: Qwen4's engine built from source

Needed before any engine change (phases 3 and 4).

- **Built (2026-12-05).** Only `strata-q4-lite` is compiled; the changes of phases 3 and 4 are all in it. The
  package's other programs (`strata` at the `q4_lite` geometry, `strata-vision`) and its CUDA libraries are the
  published 0.1.75.1 package's, copied.
  - `docker/local/Containerfile.q4build`: the compiler, CUDA 13.0 on Ubuntu 24.04, as the published package was
    built (`localhost/strata-q4build:cuda13.0`).
  - `docker/local/build-q4lite.sh`: the release script's configure arguments for `engine/src/q4lite`
    (`SHAPE=q4_lite tools/packaging/build_cuda_linux.sh`), for the RTX 4090 only (`ARCH=89`). `engine/` is mounted
    read-only, the build folder is the volume `strata-q4lite-build`, so a rebuild compiles only what changed. The
    first build took 107 s (12 jobs). The program lands in `build-q4lite-fork/`.
  - `docker/local/install_q4lite_local.py`, run by `Containerfile.qwen4`: a package
    `0.1.75.2-linux-x86_64-cuda-cuda13-local` beside the published one, every file's SHA-256 in its manifest,
    `"local": true`, no signature, as `strata components add-build` makes one for the Strata engine. Strata never
    picks a local package by itself; the shape's pin (`shapes/q4_lite/.updates/state.json`) chooses it. The
    published package stays in the image. The update feed cannot replace it: the pin wins, and the feed's 0.1.75.1
    is older than 0.1.75.2.
  - The image before this step is `localhost/strata-qwen4:0.2.28-fork-1b`.
- **Measured (2026-12-05, RTX 4090, Balanced, 3 slots, chunk 256, from WSL, fresh container each):** the same
  script (`engine_compare.py`: four greedy answers alone, two at once, cold reads, an 800-token count), twice on
  each engine.

  | Engine | Greedy answers (6) | Cold read, 16,800 tokens | Counting, 800 tokens out |
  |---|---|---|---|
  | Published 0.1.75.1 | the same in both runs | 3,160 to 3,285 tokens/s | 235 to 248 tokens/s |
  | Built here, 0.1.75.2 | the published engine's, token for token | 3,190 to 3,280 tokens/s | 231 to 247 tokens/s |

  Also seen: greedy answers differ between the single path (MTP drafts) and the slot path (no drafts), on either
  engine. Both are deterministic. So a request's exact words depend on which path it took, a reason to keep
  "a hint, never state" in mind when comparing answers.
- **Seen while measuring:** once `strata_session` has been used, a request without a session cannot take slot 0
  while a live session holds it, so it runs in another slot without MTP: the count ran at about 100 tokens/s
  instead of 240. That is by design for sessions, but a client that mixes session and no-session requests pays it.

### Phase 3: `logprobs` on Qwen4

Answers problem 6.

- **Built (2026-12-05).** Always on in the fork's engine: a request that does not ask is answered as before.
  - **Engine** (`engine/src/q4lite/q4_lp.hpp`): `logprobs=K` (0 to 20) and `allowed=a,b,c` on a GEN or BGEN line.
    After the token, an `LP` line in the Strata engine's format (`emit_lp_line` in `engine/src/program/generate.cpp`):
    the token's log probability, then the K most likely ids, or only the `allowed` ids. It is read from the logits
    before penalties and temperature, and written in the same flush as the token. The first token of every request
    gets one, in every slot. The single request (slot 0) gets one for each later token too: when it asks for
    logprobs it decodes one token at a time, because MTP keeps no logits on the host. A slot's later tokens (`BT`)
    get none, as with the Strata engine. The INFO line says `logprobs=1`.
  - **Server** (`terminal/serve/q4_logprobs.py`): when INFO says `logprobs=1`, `logprobs`, `top_logprobs` and
    `allowed_token_ids` go to the engine, and the 400 is lifted. The published engine is still refused, and
    `logit_bias` still is. The server's own rules stay: with slots, logprobs only for `max_tokens` 1 (a longer
    request is a 400 that says so). The LP lines are read by the reader every engine shares.
- **Checked (2026-12-05, RTX 4090, Balanced, 3 slots, checkpoints on, from WSL), greedy, one token:**
  - "Is Paris the capital of France?": `Yes` 1.0000. "Is the Moon larger than the Earth?": `No` 0.9992. A coin
    flip: `T` 0.56, `He` 0.43. The chosen token is the most likely, its probability is the first alternative's, and
    the alternatives sum to at most 1.
  - `allowed_token_ids` (Yes/No, He/T): the two renormalised are each id's share of the two in the top-20 list, to
    4 decimals.
  - The same prompt again (the slot holds it): the same numbers. Three different prompts read cold together in
    three slots (one joint read) against each read alone: the same numbers to 4 decimals.
  - `max_tokens` 8 with logprobs: the server's 400. `logit_bias`: still a 400.
  - Requests without logprobs: the phase 2 comparison again (greedy answers alone and two at once, cold reads, the
    count). The same answers as the published engine, token for token. The count ran at 236 to 248 tokens/s.
- **Not checked:** against the GGUF build, as this plan first said. That build is Unsloth's quant, a different
  file (not downloaded here), so its numbers would differ anyway. Also not checked: `--parallel 1` (the single loop
  in `q4_serve.hpp`, where a request may ask for logprobs on every token), and the HIP build.
- **storyaiapp:** the body check goes back to `probabilities`. **Measured next:** R-014's labelled set (22 of 23
  slips caught on Flash-Next).

### Phase 4: checkpoints on Qwen4

Answers problems 3 and 5 on Qwen4, with no change to storyaiapp.

- **Built (2026-12-05), off unless asked:** `STRATA_Q4_SLOT_CKPT=N` in the container (`docker-compose.qwen4.yml`,
  from the shell: `STRATA_Q4_SLOT_CKPT=3 docker-compose -f docker-compose.qwen4.yml up -d`) or the engine's
  `--slot-ckpt N`: each slot keeps up to N checkpoints. `engine/src/q4lite/q4_ckpt.hpp` has the rules; the copy is
  `Q4Engine::ckpt_save` / `ckpt_restore` (`q4_engine.cu`), with the mixers' `save_slot` / `restore_slot`
  (`q4_mixers_fn.cu`) and the attention indexer's part (`q4_attn.cu`).
  - **What a checkpoint holds:** the recurrent state and conv history of the 30 GDN layers, the indexer state of the
    10 attention layers (its raw tail, its spare, the last block's position and one pooled row), the PLE context and
    history, the position. 63.1 MiB on Balanced, in RAM. The attention cache is not copied: the cells below the
    position still hold its tokens, the ones above are written before they are read.
  - **Where:** the last `<|im_start|>` of the prompt (the history before the new turn: the chat's next request) and the
    one before it (where the last message begins: the same context with a new question, which is how storyaiapp's
    calls differ), and `pin=N`. A first-turn mark, as upstream's engine has, is no use on Qwen4: its effort turn comes
    first, a few tokens in.
  - **Never by splitting a chunk:** the save is made at the end of the prompt chunk that reaches the mark, or the last
    chunk end before it. So a prompt read cold is read in exactly the chunks it was read in before, and a read from a
    checkpoint goes on in the same 256-token chunks a cold read would use: **the answer is the same as a cold read's,
    token for token** (checked below). It costs up to 255 tokens read again. (A joint read of several prompts at once
    is split by share already; there a segment also ends at a mark.)
  - **Valid** while the cells below it hold its tokens: whenever a slot is read from a position, its checkpoints above
    it are dropped; a reset drops them all; the least recently used makes room.
  - **The engine says** `slot_ckpt=N` in its INFO line and writes one line per checkpoint saved, used or missed
    (`q4-lite: slot 2: resumed from the checkpoint at 3072 (3174 tokens shared)`).
- **Server:** `terminal/serve/slot_ckpt.py`. When INFO says `slot_ckpt`, `strata_prefix` goes to the engine as
  `pin=N` and `"strata_checkpoint": false` as `ckpt=0` (no turn checkpoints for that prompt). The published engine
  refuses both keys, so they go to no other engine. `_slot_prefix` already counts a turn-boundary match, so phase 1a's
  restriction was not needed.
- **Checked (2026-12-05, RTX 4090, Balanced, 3 slots, chunk 256, from WSL).** A chat sequence, greedy:
  A = a 3,170-token system message and a question; B = A, its answer and a follow-up; C = the same system message and
  another question; D = A again.

  | Request | Prompt | Checkpoints off: cached, time | On (3 a slot): cached, time | Answer |
  |---|---|---|---|---|
  | A | 6,616 | 0, 3.32 s | 0, 3.08 s | the same |
  | B (the chat's next turn) | 6,717 | 6,691, 0.62 s | 6,691, 0.61 s | the same |
  | C (same context, new question) | 5,437 | 0, 2.66 s | 3,072, 1.59 s | the same |
  | D (back to A) | 6,616 | 0, 2.83 s | 3,072, 1.96 s | the same |

  B needs no checkpoint: a chat's next turn extends the last prompt and its answer, which the engine already reused.
  The same sequence in slot 2 (a session, the slot path without drafts) resumed the same way with the cold answers;
  two sessions at once kept their own checkpoints, with no error. `pin=`: a request pinning its 2,700-token system
  message with `strata_checkpoint: false` left one checkpoint, at 2,560; the next request with that system message
  read from there. With checkpoints off, the engine still answers as the published one, token for token (the phase 2
  comparison, run again).
- **Not checked:** the HIP build of `strata-q4-lite` (the same files compile for AMD through `hip_compat`; no AMD
  card or ROCm here); `--parallel 1` (`q4_serve.hpp` has the same hooks, run by nobody yet); pictures (no checkpoint
  is made or used for a request with pictures).
- **Measured next:** the replay; cached tokens per call when the 20-turn window slides.

### Phase 5: priority

Answers problem 7.

- **`strata_priority`**: `"foreground"` (the user is waiting) or `"background"`. Waiting requests are admitted
  foreground first, then in arrival order. A background request is never held back forever: after a set wait it
  counts as foreground. It hooks into the server's admission order (`_admit_next`, which already lets short prompts
  go first when asked).
- **Built (2026-12-05), server only. Nothing changes until a request is marked:** `"strata_priority": "background"`
  on `/v1/chat/completions`, `/v1/responses` and `/v1/messages` (`"foreground"` is the same as no field).
  `terminal/serve/slot_priority.py` is hooked into the control lines' queue (`_take_control`, `_admit_next`) and
  the wait for a free slot (`generate_batched`). The tests are in `terminal/serve/test_slot_priority.py`. The rules:
  - A background request gives way in two places on a batch engine:
    - the control lines (one prompt read at a time), while a new request that is not background waits for them;
    - a free slot, while a request that is not background waits for one.
  - A request without the field is foreground. A client that never sends it (another app on the same server) is
    served as before. Another client's background work never holds it back.
  - It gives way for at most `STRATA_PRIORITY_WAIT_S` (60 s) in each place, counted from when it began to wait there.
    Then it counts as foreground, so it is never held back for good.
  - Nothing is paused or stopped: a read or a decode already under way goes on. Qwen4's engine finishes any prompt
    read it has started (it ignores `BYIELD`). So a foreground request waits for that read, then goes first.
  - With `STRATA_ADMIT_SHORT_FIRST` on, background requests also come last in its order.
  - A bad value is a 400 before anything is sent. The log notes each background request that waited a second or
    more for a slot.
- **Checked on the container (2026-12-05, RTX 4090, Balanced, 3 slots, phase 6's image).** Three requests of 14,000
  to 18,500 tokens start together, and the user's request (22,138 tokens, the longest) follows 1 s later. Its time
  to the first token, two rounds each:

  | The three others | The user's first token |
  |---|---|
  | not marked | 22.7 s, 15.0 s |
  | marked `"background"` | 14.9 s, 14.5 s |

  - Marked, the user's request always went right after the read already under way (about 6 s). That is the best
    this engine allows, since it finishes a read it has started.
  - Not marked, the order was whoever took the lock first.
  - With the user's prompt the shortest of the four (12,374 tokens), both ways gave about 10.8 s: the server
    already lets a shorter prompt go first there.
- **Checked by the unit tests:**
  - Waiters for the control lines: the user's request goes before two background ones; a request without the
    field goes before a background one; a background request back from waiting for a slot still gives way.
  - The 60 s limit; a background request alone; `STRATA_ADMIT_SHORT_FIRST`; no change while nothing is marked.
  - The slot rule and its count.
  - Upstream's tests of the queue (`test_admit_order.py`, `test_control_notify.py`) pass unchanged.
- **storyaiapp:** would mark its background calls (the background update, the cast's minds) `"background"`. Not
  done yet.
- **Measured next:**
  - On the container: a user's request behind three long ones, with the three marked and not marked.
  - Then R-011's three entrances, and R-020's three minds on two slots.

### Phase 6: the prefix cache on Qwen4 (problem 4)

Why: phase 4's checkpoints did not reuse much in storyaiapp's replay (2026-12-05, phase 3's container, 3 checkpoints a
slot). In turns 60 to 65 the streamed calls resumed 2 times out of 17. Narrator (about 9,900 tokens) resumed 0 of 6,
chapter (about 11,000) 0 of 4, state update (about 21,000) 2 of 7. The engine's log had 26 resumes against 100 misses.
A checkpoint needs its slot's own attention cells. storyaiapp sends about 30 kinds of call a turn over 3 slots. A call
that starts differently reads its slot from token 0 and drops every checkpoint there. Flash-Next's conversation cache
sets a whole conversation aside, cells included, so its monitor rarely showed 0 reused.

- **Built (2026-12-05), off unless asked:** `STRATA_Q4_PREFIX_CACHE_MIB=N` in the container (from the shell:
  `STRATA_Q4_PREFIX_CACHE_MIB=8192 docker-compose -f docker-compose.qwen4.yml up -d`), or the engine's
  `--prefix-cache N`: N MiB of RAM for entries any slot can resume. It replaces the per-slot checkpoints. `PrefixCache`
  in `engine/src/q4lite/q4_ckpt.hpp` has the rules. The cells are copied by `Q4Engine::kv_save` / `kv_restore`
  (`q4_engine.cu`) and the mixers' `save_kv` / `restore_kv` (`q4_mixers_fn.cu`).
  - **What an entry holds:** a phase 4 checkpoint (63.1 MiB) and the attention cells below its position: every KV
    pool's pages and the indexer's pooled rows. With the container's `--kv int8` that is 2.9 MiB per 256 tokens (the
    engine's own count at start), about 250 MiB for a 22,000-token story; 5.6 MiB per 256 tokens with fp16 KV.
  - **Shared cells:** the cells are kept in blocks of 256 tokens. A block's key is a hash of every token up to its end,
    and entries share blocks. Prompts that start alike (the story's brief, about 2,400 tokens) keep those cells once.
  - **Found by the tokens:** an entry is used when its tokens are exactly the start of the new prompt, never by the hash
    alone.
  - **Restored into any slot:** the blocks the slot already holds (it shares those tokens with the prompt) are not
    copied again. Then the state is restored.
  - **Room:** the least recently used entry goes when the budget is full, and a block goes with its last entry.
  - **Where:** phase 4's marks (the last two `<|im_start|>` and `pin=N`), plus the first two `<|im_start|>` at least 256
    tokens in: the end of a brief that several kinds of call share.
  - **The answer:** a resumed prompt reads on from cells another read made, on that read's chunk grid. It is the same
    prompt with the same values, but not always the same in every bit as a cold read. The MTP drafter keeps its old rows
    (as phase 4 does), which can only lower its draft rate.
  - **The engine says** `prefix_cache=N` in its INFO line (the server sends `pin=` / `ckpt=0` then too). It writes one
    line per entry saved, used or missed (`q4-lite: slot 1: resumed from the cache entry at 2304 (12 tokens shared with
    the slot, 2304 copied)`).
- **Checked:** `engine/src/q4lite/q4_pcache_test.cpp` on a fake engine without a GPU. The fake's state refuses to
  restore unless the cells below it hold its tokens. The checks cover:
  - restore into a scrambled slot;
  - an exact match only, and the prompt's last token never resumed;
  - shared blocks counted once, and blocks the slot holds not copied again;
  - the budget: least recently used first, an entry larger than the budget refused without dropping the others;
  - a save that fails half way gives back what it took.

  Build: `g++ -std=c++17 -I. -I../ling32 -I../../include -I<cuda>/include q4_pcache_test.cpp` (in the build image).
  The engine builds for CUDA (sm_89).
- **Checked on the card (2026-12-05, RTX 4090, Balanced, 3 slots, int8 KV, from WSL).** storyaiapp's three sample
  requests (its `data/qwen4/requests`: mind, notes, mind; they share the brief and the opening, about 2,300 tokens),
  streamed as storyaiapp sends them but cut to 200 tokens. Between them, an unrelated call in the same session, as
  the replay interleaves its calls. Then greedy reads of the brief with a question. Each setup started fresh.

  | Request | Phase 4 (3 a slot): cached, time | Prefix cache (8 GB): cached, time |
  |---|---|---|
  | sample 1 (3,648 tokens) | 0, 3.27 s | 0, 2.80 s |
  | sample 2, after an unrelated call | 0, 2.07 s | 2,304, 1.38 s |
  | sample 3, after an unrelated call | 0, 2.49 s | 2,304, 1.64 s |
  | the unrelated call again (1,257 tokens) | 0, 0.39 s | 1,024, 0.13 s |
  | brief + question Q1 (2,293 tokens), cold | 0, 1.25 s | 0, 1.19 s |
  | brief + question Q2, another session (another slot) | 0, 1.24 s | 2,048, 0.70 s |
  | Q1 again, after an unrelated call in its slot | 0, 1.14 s | 2,048, 0.64 s |

  - Q1 again gave the same answer as Q1 cold, token for token, in both setups.
  - The engine's log shows entries restored into other slots (`slot 1: resumed from the cache entry at 2048 (14 tokens
    shared with the slot, 2048 copied)`). Seven entries took 534 MiB.
  - Sample 3 resumed at 2,304, not after the third message it shares with sample 2: a save is made at a chunk end, up
    to 255 tokens before the mark.
- **Found on the way:** on Qwen4 the effort sentence comes first in the prompt (problem 2). A call with another
  `reasoning_effort` shares only the first 9 to 16 tokens, even with the same brief. That is the replay's "9 to 17
  tokens shared". The cache cannot help there: it would take the same effort, or the effort sentence moved.
- **Not checked:** HIP (as in phase 4); `--parallel 1`; how the copies weigh on the other slots' decode (each copy
  waits for the GPU, as a checkpoint does).
- **Measured next:** the replay: cached tokens per call and the time per turn, against phase 4 and Flash-Next's run C.

### Phase 7: decode steps beside a background read on Qwen4

Why: Qwen4's batch loop reads one 256-token chunk of a prompt (about 120 ms), then runs one decode step for every
answer being streamed. So an answer streams at about 8 tokens/s while another prompt is read beside it (measured
2026-12-05 on phase 6's image: 185 to 196 tokens/s alone). This is upstream's design, not a regression. Phase 5 puts
the user's request first in the queue, but once it streams, a background read beside it still slows it this way.

- **Built (2026-12-05), off unless asked:** `STRATA_Q4_DECODE_STEPS=K` in the container, or the engine's
  `--decode-steps K` (1 to 32). The rule, in `engine/src/q4lite/q4_serve_batch.hpp`:
  - It applies only while every prompt waiting to be read is background and an answer that is not background is
    being streamed. Then a chunk is read every K-th pass, and the passes between run the decode step alone.
  - The answer gets up to K decode steps per chunk. The background read takes longer by those steps.
  - The chunks are the same as without it: the same grid and the same checkpoints. A foreground prompt waiting, a
    stop or K = 1 reads a chunk every pass, as upstream does.
  - The engine says `decode_steps=K` in its INFO line. Only then does the server add `bg=1` to the `BGEN` line of a
    request marked `"strata_priority": "background"` (phase 5). The published engine refuses that key, so no other
    engine is sent it (`slot_priority.engine_takes_bg`).
- **Checked:** the engine builds for CUDA (sm_89). The server's unit tests (`terminal/serve/test_slot_priority.py`,
  `BgKey`): the key goes only on a background request, and only to a q4 engine whose INFO says `decode_steps` above 1.
- **Checked on the card (2026-12-05, RTX 4090, Balanced, 3 slots, int8 KV, phase 7's image, from WSL).** A
  1,500-token answer (greedy, thinking off) starts; 1 s later a 13,098-token prompt with a 20-token answer arrives,
  marked `"background"` or not. "During" is the first answer's tokens/s from the long request's send to its first
  token. Two rounds each:

  | K | Marked: the answer during the read | Marked: the read | Not marked: the answer during the read | Not marked: the read |
  |---|---|---|---|---|
  | 1 | 8, 8 tok/s | 5.6, 5.8 s | 8, 8 tok/s | 7.6, 6.1 s |
  | 4 | 23, 23 tok/s | 7.1, 7.1 s | 11, 8 tok/s | 5.9, 5.8 s |
  | 8 | 36, 36 tok/s | 9.1, 9.0 s | 9, 8 tok/s | 5.4, 5.5 s |

  - K = 1 is upstream's 8 tok/s. With K, a marked read gives the answer about 3 times (K = 4) or 4.5 times (K = 8)
    as many tokens, and itself takes 25% or 60% longer. A read that is not marked is unchanged.
  - Before the read the answer ran at about 160 tok/s; after it, about 80, in every row. The answer runs alone with
    the MTP drafter until the second request comes, then moves to a batch slot. It stays there without the drafter
    for the rest of its answer, even once it decodes alone again (upstream: MTP only on the single-request path,
    `q4_serve_batch.hpp`). That is part of problem 8.
- **Not checked:** that a background read gives the same tokens with K > 1 as with K = 1 (its chunks are the same, but
  no token-for-token comparison was run). HIP is not built.
- **Left off in the container** (K = 1): storyaiapp does not mark background calls yet, and in its Q4D replay the
  narrator streamed alone in 25 of 28 calls, so nothing would change. Turn it on with
  `STRATA_Q4_DECODE_STEPS=4 docker-compose -f docker-compose.qwen4.yml up -d` once background calls are marked.

### Phase 8: an alone request takes the drafter on Qwen4

Why: Qwen4's MTP drafter runs only for the single request (slot 0, about 160 tok/s on the RTX 4090); a request in
another batch slot decodes without it (about 100). Phase 1b kept slot 0 for the session that held it, so a request of
another session that was alone was read in its own slot. The trace's `alone` / `beside` counts (2026-12-05) showed
the cost in storyaiapp's Q4E replay (turns 60 to 69, phase 6's cache on):

| | Tokens | Made alone in a slot | Beside others | On the drafter path | Speed in a slot |
|---|---|---|---|---|---|
| Her mind | 59,280 | 58,482 | 356 | 0 of 62 calls | about 100 tok/s |
| Narrator | 20,836 | 20,601 | 0 | 0 of 26 calls | about 101 tok/s |
| All calls | 116,241 | 81,934 (70%) | 722 | | |

The side calls held slot 0 (321 of their 355 calls took the drafter path). Almost nothing ran beside another request,
so moving a stream mid-answer would not help; where a request starts does.

- **Built (2026-12-05), off unless asked:** `STRATA_Q4_SOLO_ALONE=1` in the container. With the engine's prefix cache
  on (INFO `prefix_cache`), a request that is alone takes the single-request way whichever session holds slot 0, and
  its session claims slot 0. The start of its prompt comes back from the cache, and later so does the other
  session's. Without the cache, nothing changes. `slot_sessions.solo_alone` and `StrataEngine._session_solo`.
- **Checked:** the unit tests in `terminal/serve/test_slot_sessions.py`: an alone request takes slot 0 from another
  session with the switch and the cache; without either, the phase 1b rule as before; never while slot 0 is busy.
- **Measured (2026-12-05, RTX 4090, Balanced, 3 slots, int8 KV, prefix cache 8 GB):** storyaiapp's replay Q4F
  (turns 60 to 69, phase 8 on) against Q4E (the same turns, phase 8 off). Q4F differs in two more ways: the story
  reached its ending at turn 68, so 9 turns were played and turn 68 includes the last pages, and the kept notes'
  mending call quoted its notes (a handful of short calls a run). From storyaiapp's figures:

  | | Q4E | Q4F |
  |---|---|---|
  | Turn, median and longest | 125 s, 181 s | 95 s, 161 s |
  | First words, median | 55 s | 27 s |
  | Kept notes' update, median | 34 s | 18 s |
  | Her mind's `cached_tokens` share | 81% | 86% |
  | The narrator's reply's `cached_tokens` share | 53% | 56% |

  From the server's trace (Q4F: the first 382 of storyaiapp's requests after the switch, the replay's own count):

  | | Q4E | Q4F |
  |---|---|---|
  | Her mind: calls on the drafter path | 0 of 62 | 41 of 44 |
  | Her mind: decode speed, median | 100 tok/s | 154 tok/s |
  | The narrator: calls on the drafter path | 0 of 26 | 25 of 26 |
  | The narrator: decode speed, median | 101 tok/s | 159 tok/s |
  | Tokens made alone in a slot | 70.5% | 6.5% |
  | Her mind's first token, median | 0.76 s | 0.84 s |

  - The estimate before the run was about 29 s a turn; the median turn fell by 30 s.
  - A restore from the cache shared as much as the session's own slot had (her mind 80% and 82% of its prompt tokens
    in the trace, the narrator 72% both times) and cost about 0.1 s more to the first token.
- **On in the container** since then (`STRATA_Q4_SOLO_ALONE=1`, the compose default).

### Phase 9: a request left alone in a slot goes back to the drafter on Qwen4

Why: phase 8 picks the path when a request arrives. One that arrives while another request holds slot 0 is read in a
batch slot. It stays there without the drafter for its whole answer, even once it is alone. In storyaiapp's Q4J and Q4K
(2026-12-06, RTX 4090, 3 slots, prefix cache 8 and 16 GB) this hit the kept notes' update: the story call after the
narrator, 10 a run, about 1,350 tokens each. From the server's trace and done lines:

| The kept notes' update | Q4J | Q4K |
|---|---|---|
| On the drafter path | 5 calls, 7 to 9 s, 165 to 205 tok/s | 6 calls, 7 to 13 s (13: a prompt read cold), 189 to 201 tok/s |
| In a batch slot | 5 calls, 14 to 21 s, 54 to 105 tok/s | 4 calls, 14 to 21 s, 64 to 101 tok/s |
| Tokens made alone in the slot | 5,457 of their 6,375 | 4,705 of their 5,082 |

Each of them started while a check was running, then wrote most of its answer alone. All long calls (300 tokens or
more) in a batch slot made 9,722 tokens alone in Q4J and 7,425 in Q4K.

- **Built (2026-12-06), off unless asked:** `STRATA_Q4_SOLO_AGAIN=1`, with phase 8 and the prefix cache. Upstream
  already sends a request that is left alone in a slot back to the solo path, but only on an engine with a slot cache
  (INFO `slot_cache=1`), and strata-q4-lite has none. With the switch, `StrataEngine._may_go_solo` counts the prefix
  cache instead. The slot is stopped (`BSTOP`), and the solo path (GEN, slot 0) resumes the request from the entry its
  own read saved. It reads the rest of its prompt again (under 256 tokens), and what it has written. At most twice a
  request, and only with 32 tokens or more still allowed (upstream's limits). `slot_sessions.solo_again`.
- **The trace** gets `back=N` at the end of its line: the moves back. `slot` stays the slot the request was read in,
  also through a later pass of the request (a thinking budget's wrap-up).
- **Checked:**
  - `terminal/serve/test_slot_sessions.py`: the switch needs phase 8, the cache and Qwen4. `_may_go_solo` keeps its
    rules (twice at most, 32 tokens left, not with pictures, not while another slot is busy or someone waits).
  - `terminal/serve/test_parallel_yield.py`, over the fake engine with `prefix_cache` in its INFO: a long request
    whose neighbour finished goes back to the solo path with the switch (a GEN after the BGENs), and stays in its slot
    without it.
  - `terminal/serve/test_slot_trace.py`: the `back` field.
- **Measured on the card (2026-12-06, RTX 4090, 3 slots, prefix cache 16 GB):** one of Q4K's kept notes' updates
  (a prompt of 20,313 tokens, about 1,400 tokens out) sent 0.05 to 0.3 s after the check before it (2,383 tokens).
  The check arrived first and held slot 0, so the update was read in slot 2. First its prompt alone (`max_tokens`
  1), so both images resumed it at 20,224. Not streamed, the request's own sampling.

  | | Image p15 (phase 9 off) | Image p16 (phase 9 on) |
  |---|---|---|
  | Updates | 3 | 5 that went back (`back=1`) |
  | Where it decoded | slot 2: 1,418 to 1,425 tokens alone | slot 2 until the check ended (12 tokens beside it at most), then the solo path |
  | Time | 14.2 to 14.6 s | 7.5 to 9.1 s |
  | Speed (done line) | 100 to 108 tok/s | 163 to 171 tok/s |
  | Per token | 10.0 ms | 6.2 ms (median) |

  - The move: the engine resumed the update in slot 0 from the cache entry at 20,224, copying its cells
    (`20224 copied`). One more update arrived after its check had ended and took the solo path at once: 8.5 s,
    167 tok/s, about what the moved ones took.
  - Not measured: a whole turn. storyaiapp's replay shows that.
- **On in the container** (`STRATA_Q4_SOLO_AGAIN`, 1 in the compose file since 2026-12-09; before that 0, and passed
  from the shell). Served on since 2026-12-06 16:37, first for storyaiapp's replay (image p16). Off:
  `STRATA_Q4_SOLO_AGAIN=0 docker-compose -f docker-compose.qwen4.yml up -d`.
- **Open (2026-12-11, from the trace and the logs; cause not found).** Three requests in slot 1 or 2 made thousands of
  tokens alone without moving: two storyteller calls with an 8,192-token thinking budget (traces 8601 and 11247: 5,440
  and 4,359 tokens alone; in the second, 34 s at about 123 tok/s against about 163 on the solo path) and one side call
  in H4 (2,615). Each moved once (`back=1`), at its budget's wrap-up pass. The engine log shows that pass read back into
  its slot first (resumed at 13,056, 21,493 tokens shared) and then moved to slot 0, reading its 8,450 written tokens
  again (about 4 s without a token). Requests in slot 0 moved as expected (a median of 6 to 9 tokens alone). Reading
  `_may_go_solo`, `_session_solo` and `bmtp_step`'s `stop_req` found no rule that keeps them there. Cost in trace
  11247: about 10 s.
  - **Not reproduced (2026-12-11, the card free, my own neutral prompts, `scratchpad/p9_repro.py`, `p9_busy.py`).** In
    every run the long request moved within 1 to 4 tokens of being alone: in slot 0 or slot 2; thinking with a budget;
    beside a story call and short calls coming and going for 22 to 28 s; with storyaiapp's writing fields
    (`top_p`, `top_k`, `presence_penalty`, `strata_thinking`, `strata_prefix`) and a 21,552-token prompt; and beside
    decision calls (`strata_constrained`, `strata_value_probs`, `strata_format_position`) after its session ran alone.
    The server was not idle before trace 11247 either (a request every one to two minutes from 10:59 UTC).
  - **A line that says why, with `STRATA_SLOT_TRACE` on (2026-12-11).** A request that makes 64 tokens in a row alone
    in a slot without a move prints `[strata] phase 9: slot N made 64 tokens alone and stays (...)` with every
    condition `_may_go_solo` reads (moves, tokens left, the switches, busy slots, waiting, admitting, releasing). One
    stopped for the move that still decodes 64 tokens later prints that, and one whose stop ends otherwise prints its
    BDONE. Nothing changes without the trace. `test_parallel_yield.py` checks both ways.
  - **What the line found (2026-12-14: p28, 15,350 requests since 2026-12-11 20:38 UTC, about 10 playthroughs).** 151
    lines, all with the same cause: `moves=2/2`, the request had used both moves back to the solo path. 150 of them
    are in slot 0, and every one is a long call of a `<id>:side` session (out of 8,894 side calls). How it happens:
    1. A long side call (500 to 2,000 tokens, effort none or low) runs on the solo path, in slot 0.
    2. A short call of the same session arrives (a median of 11 tokens). It needs the control lines (`waiting`), so
       the long call gives way and goes on in batch slot 0.
    3. The session rule (`STRATA_SESSION_WAIT_S`, 5 s) makes the short call wait for its session's slot, slot 0,
       although slots 1 and 2 are free (`admitting=1` in the lines; 141 of 142 times the same session). It waits
       with the control lines given back, so phase 9 sees the long call alone and moves it back to the solo path.
       The short call takes the control lines again to look for its slot, and the long call is pushed out again.
    4. After two moves the long call stays in slot 0 to its end, alone at about half speed: requests of 300+ tokens
       90% alone in a slot ran at a median of 111 tok/s (effort none) and 100 (low), against 208 and 163 on the solo
       path. 56,786 tokens went that way, about 225 s more (estimate from those medians).
    5. The short call takes a free slot after its 5 s anyway (`why=other` or `empty`; its prompt shared 9 to 52
       tokens with the slot in most of them). 132 side calls waited 1 s or more, 525 s in all.
    - The original finding (a request alone in slot 1 or 2 that had moved once or never) did not come back: no line
      with fewer than 2 moves, and of the 147 requests 64+ tokens alone in a slot, all but one had moved twice.
    - Two changes answer it: a session request waits for its slot only when its prompt goes on from what the slot
      holds (a short side call shares a few tokens with it); and a move from batch slot 0 is not counted (the solo
      path is slot 0 too: the engine continues it without reading anything again). Built as phase 9b (below).
  - **Phase 9b (built 2026-12-14 on branch `phase9b`, image p29 65b7c40c6ad2; two switches, both off unless set).**
    - `STRATA_SESSION_WAIT_CONTINUES=1`, with the prefix cache on: a request waits for its session's busy slot only
      when its prompt continues the prompt that slot reads. Any other prompt takes a free slot at once. strata-q4-lite
      goes on from a slot's live state only for a prompt that starts with all of it; any other prompt resumes from the
      prefix cache, which every slot shares, so waiting gains it nothing.
    - `STRATA_Q4_SOLO_AGAIN_SLOT0=1`, with phase 9: a move from batch slot 0 back to the solo path does not count
      toward the two (at most 16 such moves). The solo path is slot 0's conversation, so the engine goes on from the
      live state. The trace line gets `back0=` (of `back`, the moves from slot 0) once there was one.
    - Tests: the wait rule and the switches; a long reply pushed into slot 0 three times by the fake engine (back to
      the solo path three times with the switch, twice without); a session's short request beside its long one (no
      wait with the switch, the whole wait without). py-serve in Linux containers at ef2b54e7a: 2,924 passed, none
      failed.
  - **On the card (2026-12-14, p29, RTX 4090, my own neutral prompts, greedy, effort none).** A long call cut at 1,500
    tokens, and four short calls of the same session: the first at 2 s, each next one 2.5 s after the last ended. Two
    runs a setting, each on a fresh start (the cache empty); the column without short calls is the same long call alone.

    | | Switches off | Switches on | No short calls |
    |---|---|---|---|
    | The long call | 13.6, 13.2 s | 9.3, 9.8, 9.1, 9.6 s | 9.0, 8.9 s |
    | Its speed after the first token | 114, 115 tok/s | 158 to 171 tok/s | 173, 172 tok/s |
    | Its tokens made alone in a slot | 1,217, 1,149 | 7 to 9 | - |
    | Its moves back to the solo path (`back=`) | 2, 2 | 3, 3 (`back0=3`) | - |
    | The first short call | 5.41, 5.34 s (waited 5.19, 5.12 s for slot 0) | 0.12 to 0.23 s | - |
    | The four short calls together | 5.66, 5.71 s | 0.56 to 1.16 s | - |
    | `phase 9:` lines | 8 | 0 | - |

    - Each move back paused the long call about 0.08 s, also at 7.9 s with about 1,250 tokens written. In the hold
      test, reading 1,276 tokens again paused it 0.35 s: these moves read nothing again. A short call's arrival, which
      pushes the long call into slot 0 and reads beside it, paused it 0.12 to 0.33 s.
    - With the switches off, the first short call waited for slot 0 and then took slot 1, and the session moved there,
      so the next three did not wait: storyaiapp's sessions meet the wait again each time the long call takes slot 0.
    - The long call's text differs between runs in both switched columns (greedy, but where it changes between the
      solo path and a slot changes the arithmetic); alone, both runs gave the same text. Every long call ran to 1,500.
    - Not measured: storyaiapp's own calls. After the test p28 serves again as before (`STRATA_Q4_HOLD=1`).
  - **Served for storyaiapp since 2026-12-14 10:18 PST** (p29 as `:0.2.29-fork`, with `STRATA_Q4_HOLD=1
    STRATA_SESSION_WAIT_CONTINUES=1 STRATA_Q4_SOLO_AGAIN_SLOT0=1` from the shell; the compose defaults stay 0, so a plain
    `up -d` turns all three off). The way back: p28 (7430e7badf25) with `STRATA_Q4_HOLD=1`. After storyaiapp's next run:
    the side calls' `wait_slot`, the long calls' speed and `back0=`, and the `phase 9:` lines.
  - **What storyaiapp's runs showed (2026-12-14 10:18 PST to 2026-12-19 12:47 PST).** p29 with both switches and the
    hold, 20,950 requests, about 10 playthroughs. The restarts of 2026-12-15 17:17 and 2026-12-17 11:42 PST were clean
    stops and starts with the same settings (every start says "hold on" and "prefix cache on"; `back0=` in each period).

    | | p28 (2026-12-11 to 12-13, 15,350 requests) | p29 |
    |---|---|---|
    | Requests that waited 1 s or more for a slot | 132 (525 s) | 0 |
    | `phase 9:` lines | 151 | 3 |
    | Tokens made alone in a batch slot | 64,632 (1.5% of 4.37 M) | 3,700 (0.03% of 11.9 M) |
    | Effort none, 300+ tokens, solo path only: median | 208 tok/s (563 requests) | 221 tok/s (1,651) |
    | Effort low, 300+ tokens, solo path only: median | 163 tok/s (1,161) | 168 tok/s (2,332) |
    | Side calls, effort none, 300+ tokens: median | 205 tok/s | 210 tok/s |

    - The 3 lines are in slots 1 and 2, with both counted moves used (moves from those slots count, as designed); 1,165
      tokens alone. Moves from slot 0 (`back0=`): 204 requests, at most 8 on one; the cap of 16 was never reached.
    - The hold: 897 wrap-ups (560 at 4,096, 224 at 2,048, 64 at 1,024, 48 at 256, 1 at 560). The engine resumed from a
      cache entry while sharing 900+ tokens more with the slot (a wrap-up reading its thinking again) 24 times, 37,039
      tokens. With the hold off (2026-12-10 02:28 to 12-11 19:51 UTC) it did so 47 times for 50 wrap-ups, a median of
      2,558 tokens, 144,543 in all. So 97% or more of the wrap-ups of 1,024+ continued the slot. At the hold-off rate
      (2,891 tokens a wrap-up) and about 3,000 tokens a second, about 14 minutes of reading saved (an estimate). On p28,
      with the hold on, 125 such resumes for 315 wrap-ups of 992+: likely the session wait taking slot 0 from the
      wrap-up pass (not checked).
    - storyaiapp's traffic changed: 40% of requests name no session (16% before); two names without a playthrough id
      appeared, `side` (4,084) and `narrator` (3,215); `<id>:side` 3,875 (8,894 before). 1,429 long effort-none calls,
      most of them with no session, ran 90%+ beside others at a median of 56 tok/s (1,115 between 50 and 59): three at
      once without drafting (`BATCH_MTP_MAX=2`), about 165 tok/s in all against about 220 for one on the solo path.
      Three calls of their median 784 tokens: about 14 s together, about 11 s one after another (an estimate from the
      speeds; reads not counted). Neither switch touches these calls.
    - No error lines in the server or engine log. 31 tool-call blocks did not read as a call of a declared tool and
      went back as text (no earlier count to compare with).
    - The server log moves to `.1` at a start once it is over 10 MB (one `.1` kept). Copies of the 2026-12-11..12-13 and
      12-14..12-19 logs are in `/root/strata-log-archive/` in the podman VM.
  - **The wrap-up re-reads the thinking (found on the way).** At a thinking budget the next pass's prompt is the prompt,
    the thinking and the wrap-up. strata-q4-lite continues from what a slot holds only when its tokens begin the new
    prompt. It has decoded past the cut by then (the stop arrives a few tokens late; a drafted window keeps several at
    once), so it resumes from the last cache entry (the prompt's end) and reads the whole thinking again: calls 2 and
    3 of 2026-12-11 (8,454 tokens, about 2.8 s each), and the 1,500- and 4,000-token budgets of my runs. A request in a
    slot pays twice: its own slot is freed only at its BDONE, so the wrap-up pass is read in that slot again, then
    phase 9 moves it (trace 11247: about 5 s). The log holds 140 wrap-ups in 12,068 requests (61 at 4,096, 32 at
    1,024, 14 at 8,192): about 145 s in all, a few seconds a story run. The fix would be an engine stop exactly at the
    budget (the `hold=` key strata-q4-lite does not take) so the next pass continues the slot; not started.
  - **The hold (Q4-HOLD, built 2026-12-11, not yet run on the card).** Upstream's server already sends its budget as
    `hold=N:ID` (the tokens left, and `</think>`) to an engine whose READY says `hold holdb`, and continues a pass that
    ended with finish `hold` from the live session. strata-q4-lite now takes the key with `STRATA_Q4_HOLD=1` (and
    `--parallel` 2 or more): the single request's drafted windows read the cut as their limit, so none runs past it,
    and a batch slot ends at it (a proposal is checked only when both tokens fit). The pass then holds exactly what it
    emitted but its last token, and the wrap-up reads only its own few tokens. `</think>` before the cut lifts it. Off
    (unset or 0): READY as before, so the server sends no key. Image p28 (7430e7badf25). The server's own tests of the
    hold pass, plus one for the Qwen4 kind's GEN and BGEN lines.
  - **On the card (2026-12-11, p28, RTX 4090, my own neutral prompt, greedy, a 1,200-token budget; on and off on the
    same image).**

    | | Hold off | Hold on |
    |---|---|---|
    | Pause at the cut, alone | 0.35 s | under 0.06 s (not among the 3 longest) |
    | Pause at the cut, in a batch slot beside a long reply | 0.38 s | 0.06 s |
    | What the slot held for the wrap-up pass | 1,276 tokens, 3 past the cut; 1,274 matched | 1,273 (the prompt's 74, 1,199 of thinking); all matched |

    - The pause is the wrap-up pass reading the prompt and the thinking again (a 74-token prompt has no cache entry). On,
      the pass reads only its own few tokens.
    - The thinking, with its wrap-up, is the same on and off (1,682 characters). The answers agree for their first 151
      characters, then differ in wording. Off, the thinking is read again through the prompt path; on, the answer goes
      on from the state that wrote the thinking. Each way gives the same text alone and in a slot.
    - A 4,000-token budget the thinking did not reach: on and off byte for byte the same.
    - Off (`STRATA_Q4_HOLD=0`): no hold line at the start, and the slot ran past the cut as before.
    - Not measured: storyaiapp's long calls. The pause grows with what is read again; on 2026-12-11 that was 8,454
      tokens, about 2.8 s a wrap-up. After the test, p27 serves again (without the hold).
  - **Served for storyaiapp since 2026-12-11 12:38 PST** (p28 as `:0.2.29-fork`, `STRATA_Q4_HOLD=1` from the shell; the
    compose default stays 0 until storyaiapp's numbers). Off again: `docker-compose -f docker-compose.qwen4.yml up -d`
    without the variable. The way back to the image before: p27 (0ffef4a175b1).

### The prefix cache's size: what its drops cost (Q4J and Q4K)

Why: phase 6's 8 GB cache was full after storyaiapp's runs (99 to 100 entries, 8,130 to 8,180 of 8,192 MiB in the
engine's log, 2026-12-06), so every new entry dropped an old one. Whether a bigger cache gives more reuse depends on
whether the dropped entries would have been used again, and the engine said nothing about its drops.

- **Built (2026-12-06), log lines only:** the engine counts what the budget costs. It keeps the last 4,096 dropped
  entries as a position and a hash of their tokens (never the tokens). A lookup that a dropped entry would have taken
  further than what it found is *lost to a drop*, and the tokens between are read again. Nothing changes which entry is
  kept, found or dropped. In the engine's log (`/data/state/strata/launch/docker.engine.log`):
  - the save line ends `; dropped N (X MiB)` when the save dropped entries;
  - the lookup line ends `; a dropped entry started it to P`;
  - once a window has run a minute, at the next event, one line sums it up with the times of its first and last event
    and the run so far: `q4-lite: prefix cache 23:41:07-23:42:05: 31 lookups (24 resumed, 3 lost to a drop: 6912 tokens
    read again), 12 saved, 12 dropped (1480 MiB), 0 refused; 99 entries, 8150 of 8192 MiB; since start: ...`.
    The last window of a run is printed only by the next event, so the run's totals can miss its last minute.
- **And the trace line's `ctx=`** (server): the prompt and the answer's room (max_tokens after the context check) of the
  engine's context per slot, `ctx=31340/49152`. The server refuses a request over it (a 400).
- **Checked:** `engine/src/q4lite/q4_pcache_test.cpp`: drops and their bytes counted; a dropped prompt, one that goes on
  past it and one that found a shorter entry are lost by the right number of tokens; a prompt that differs at the
  entry's last token, a limit below it and an entry saved again are not; the minute's line and its new window; the
  ring keeps the last 4,096 drops. `terminal/serve/test_slot_trace.py` for `ctx=`.
- **To measure:** storyaiapp's Q4J (the image with the counts, cache 8 GB, as for Q4H otherwise), then Q4K (16 GB,
  nothing else changed): `STRATA_Q4_PREFIX_CACHE_MIB=16384 docker-compose -f docker-compose.qwen4.yml up -d`. The
  Podman VM has 50 GiB, 23 GiB of it free while serving with 8 GB (2026-12-06).
- **Measured (2026-12-06):** storyaiapp's 10-turn replay on image p15 with three slots, run twice, once at each size.
  The counts come from the engine's per-minute lines. The last 47 s of Q4K come from its per-event lines, because no
  later event printed that minute. Requests and tokens come from the server's trace lines. Turn times are storyaiapp's.

  | | Q4J, 8 GB | Q4K, 16 GB |
  |---|---|---|
  | Run (PST) | 15:05:27 to 15:23:33 | 15:36:54 to 15:52:25 |
  | Requests | 462 | 408 |
  | Lookups, resumed | 484, 205 | 428, 185 |
  | Lost to a drop | 27 (36,608 tokens read again) | 3 (1,280 tokens) |
  | Saved, dropped | 599, 532 (42,763 MiB) | 525, 327 (26,608 MiB) |
  | Refused | 0 | 0 |
  | Cache full | from minute 2 (94 to 99 entries) | from minute 6 (195 to 200 entries) |
  | Prompt tokens reused | 50.9% | 52.4% |
  | Median turn | 93 s | 84 s |

  - What the drops cost Q4J: one story prompt of 25,601 tokens was read from the start. Its first token took 7.6 s;
    the story prompts around it resumed at about 20,000 tokens and took 1.8 to 2.0 s. A dropped entry would have
    started it at 20,480. The other 26 lookups lost to a drop were checks, 256 to 2,560 tokens each, 16,128 in all.
  - The runs differ by more than the cache: Q4K sent 408 requests to Q4J's 462 (338 checks with effort none to 382).
    It read 992,773 prompt tokens to Q4J's 1,138,797. Drops explain 35,328 of those 146,024 tokens. So most of the 9 s
    off the median turn is the run's own variation, not the cache.
  - Read from the start, or almost, in both runs at either size: besides the run's first prompt, three story prompts a
    run of 19,675 to 22,930 tokens (0 to 4,864 reused, 6.1 to 7.2 s to the first token). No saved entry started them
    further, so a bigger cache does not help them. They are storyaiapp's chapters: every 10 turns a chapter replaces
    the window's ten oldest turns, so the story prompt changes right after the earlier chapters (Q4J: the chapter
    written at 15:10:11, the 22,777-token read at 15:10:56). storyaiapp's issue 059 will send the new prompt's start
    once with `max_tokens: 1` after a chapter, so the next story call finds an entry.
  - **Kept at 16 GB** (storyaiapp's decision, 2026-12-06): the compose default is now 16384.
  - Memory: with 16 GB full, the VM had 6.8 GiB available and its swap unused (2026-12-06, after Q4K). A bigger cache
    does not fit beside the model.

### Value probabilities in a structured answer (`strata_value_probs`)

Why: storyaiapp's checks follow SemIf (TheoLeeCJ/SemIf-OpenJev): a state, a question and typed options in, a probability
for each option out. On Flash-Next they ask one lettered token a question and read each option's probability from
`top_logprobs`. On Qwen4 that is one request a question (Q4D: 2,638 requests, slower turns), so its checks went
structured, one call a check, and lost the probabilities: their certainty line (0.8) never applies there.

- **Built (2026-12-06), opt-in per request:** `"strata_value_probs": true` on `/v1/chat/completions` with a
  `json_schema` response_format. The choice gets `strata_value_probs`: for each value the schema makes an enum, a const
  or a boolean, the entry of the token where the value's first character is (a string's, after its quote): the
  token, its logprob and its `top_logprobs` (the request's own, else 10), keyed by path (`q1`, `slips[0].kind`). The
  client maps the tokens to its options. The response's own `logprobs` stays out unless the request asked for it.
  `terminal/serve/value_probs.py`.
- **Engine:** a batch slot that asks for logprobs writes them on each token's `BT` line (`BT <slot> <id> LP ...`;
  INFO `bt_logprobs=1`). Upstream wrote them only for a slot's first token, and the server refused longer replies
  with logprobs in batch slots; with `bt_logprobs=1` it no longer does. The single request already wrote them for every
  token (decoding one at a time, without the MTP drafter). Both now write the line with `lp_line_fast`: the same
  numbers to 6 decimals as `lp_line`, 0.59 ms a line against 0.97 (`engine/src/q4lite/q4_lp_test.cpp`, -O3, 248,320
  ids, i9-13900KF).
- **Checked:** `terminal/serve/test_value_probs.py` (the field, the request it makes, the token at each value's start:
  split and merged tokens, fenced JSON, `$ref`, `anyOf`, `const`, arrays; over HTTP, streamed and not). The server's
  reading of `BT` lines' LP is not unit-tested; it is checked on the card.
- **Not checked yet:** on the card, and the cost: a request that asks decodes without the drafter on the single path,
  and its tokens' lines cost about 0.6 ms each on the engine's one loop.
- **The cost, measured in Q6M** (storyaiapp on p23, 2026-12-08 15:40-15:57 PST, from the trace's `drafts=` and the
  done lines). Its 294 decisions all asked for value probabilities. They ran alone on the single path, the drafter's,
  and drew no drafts at all: 15,270 tokens in 112.8 s of decoding, 135 tok/s. The 65 constrained side calls without
  the field drafted (85% accepted) at 190 tok/s. If the decisions drafted as well, about 33 s less a run (an
  estimate). Two ways:
  - storyaiapp asks only where it reads the probabilities;
  - the engine keeps the probabilities of the tokens a draft window accepts. The window's verify step computes the
    model's logits for every row anyway (`q4_mtp.cu`; `q4_lp.hpp` says "MTP windows keep no logits on the host"),
    so an LP line per accepted token would come from the device's top entries. That is engine work in the
    graph-captured windows.
  - storyaiapp reads the probabilities on about 280 of the 294 decisions (a certainty line), so the first way gains
    little; they asked for the second.
- **Built (2026-12-08): `STRATA_Q4_LP_SPEC=1` (Q4-LPSPEC), off unless set.** The engine already had a cycle that brings a
  window's logits to the host: sampling, and greedy with penalties, decide acceptance there (`spec_accept_sampled_host`;
  for a greedy request it keeps the same tokens as the device cycle, `force_host` in the tests). A request that asks for
  logprobs now drafts in that cycle, and each produced token's LP line is written from the window row it was decided
  from (`SpecDecoder::emit_row`, `q4_mtp.hpp`; the rows are the raw logits, before penalties, as the LP lines always
  were). Without the variable, or without logprobs, nothing changes. Compose passes it (`STRATA_Q4_LP_SPEC`, default 1
  since 2026-12-09; served on since 2026-12-08 16:23 PST, image p24).
- **Measured on the card** (p24 = image 636e4bf33d34, RTX 4090, Balanced, 2026-12-08 16:14-16:28 PST): Q6M's 311
  value-probability requests resent as sent (not streamed, temperature 0), each arm from a fresh start (an empty prefix
  cache), scratchpad `lpspec_test.py` / `lpspec_compare.py`:

  | | decoding | tok/s | drafts accepted | wall time |
  |---|---|---|---|---|
  | off (as p23) | 15,354 tokens in 111.2 s | 138.1 | none | 317.9 s |
  | on | 15,364 tokens in 77.7 s | 197.7 | 10,065 of 10,354 (97.2%) | 272.1 s |

  - Answers: 307 of 311 byte-identical. The 4 others differ (near-ties: a batched window's numbers are not the
    single token's, which upstream's header already says of every drafted request).
  - Values in the identical answers: 2,498 of 2,508 entries the same token. The probability of the top allowed option
    moved by a median 0.00001, 0.022 at the 99th percentile, 0.078 at most. Of 2,438 entries, 5 crossed 0.8, 10
    crossed 0.9 and 4 crossed 0.5. The large differences in `top_logprobs` are deep in the tail (logprobs -10 to -18).
  - So the decisions' decoding takes 30% less time (33.5 s on this set, as estimated), and their probabilities come
    from the same window logits that choose the tokens.
- **Added the same day, `allowed_top_logprobs`:** each entry also carries the alternatives the schema allows at that
  place (an option of the enum, `true` or `false`), renormalised so they sum to 1. The check is the one
  `strata_constrained` uses (below); the list is there when the schema is one that check holds, and left out from the
  first place where the answer's text is not what it allows. The shape storyaiapp was sent:
  `choices[0].strata_value_probs["moved[0].about"] = {value, token, logprob, top_logprobs: [{token, logprob, bytes}],
  allowed_top_logprobs: [...]}`; the answer itself, when it is the enum, is keyed `$`.

### Constrained answers (`strata_constrained`)

Why: a structured answer the model writes outside its schema is a 502 for the client, and storyaiapp sends the turn
again. Their runs counted them: Q4H 11 of 472 structured answers, Q4E 24.

- **Built (2026-12-06), opt-in per request:** `"strata_constrained": true` on `/v1/chat/completions` with a
  `json_schema` response_format and no tools. The server checks each token of the answer (not the thinking) against the
  schema as it arrives. At a token the schema forbids it stops the pass, reads the model's 20 most likely tokens there
  (a one-token pass with logprobs), takes the most likely one the schema allows (greedy; sampled: drawn among the
  allowed at the request's temperature) and lets the model go on. With none of the 20 allowed, or after 32 slips, it
  writes the shortest valid end itself. A text after the whole answer ends it there. Steps the model gets right are not
  touched: the drafter, the slots and the prefix cache work as before.
- **What it holds to:** `type` (one or a list), `properties`, `required`, `additionalProperties` (false: the listed
  keys only), `enum`, `const`, `items`, `minItems`, `maxItems` (no comma after the last allowed item), `minimum`,
  `maximum`, `exclusiveMinimum`, `exclusiveMaximum`; each key once; the bare JSON value (no fence), at most 64 blank
  characters in a row. Inside a string, only the quoting and escaping. Not held to while writing (the server's check
  after the answer still is): `pattern`, `format`, `minLength`, `maxLength`, `multipleOf`, `uniqueItems`. A schema with
  `anyOf`, `oneOf`, `allOf`, `$ref`, `not`, `if`, `patternProperties`, `prefixItems` and the like is a 400.
- **What the response says:** `choices[0].strata_constrained = {"replaced": N, "completed": bool}` (on the last chunk
  when streamed). The server's log has a line per replaced token (counts only), and the trace line `fixed=N`. With
  `strata_value_probs` too, a replaced token's entry is the probe's: its own logprob and the alternatives there. A
  completed answer has no value probabilities (the written end has no logprobs, so the entries no longer spell it).
- **Each replacement by path (added the same day, storyaiapp's ask):** `strata_constrained.replacements` lists them:
  `{"path": "moved[0].about", "at": "value", "logprob": -14.2, "wanted": "ellis_ribs_fine"}`. `path` keys the value
  as `strata_value_probs` does (`$` is the answer itself); `at` is `value`, `key`, `between` (a comma, colon or
  bracket) or `end` (text after the answer); `logprob` is the model's own logprob of the token put in (null when the
  server wrote the end or ended the answer); `wanted` is what the model was writing there, read on greedily by the
  probe (at most 12 tokens) to the value's or key's end. So a client can drop a forced value, or its list item, instead
  of keeping a guess. `wanted` is the answer's text: it goes to the client only, never to the server's log.
- **Checked:** `terminal/serve/test_constrained.py`: the checker (objects, keys, enums, numbers and their bounds,
  arrays, blank runs, the shortest valid end) and over HTTP with a scripted model that slips: a wrong type, an early
  `}`, nothing allowed (completed), text after the answer, streamed, sampled, inside thinking, with value probabilities.
  `terminal/serve/constrained.py`.
- **Measured on the card (2026-12-06, image p14, Qwen4 on the RTX 4090, 8 GB prefix cache):** storyaiapp's
  structured requests from the 45 s before each of the 33 structured 502s of Q4E, Q4H and Q4I (192 requests, read
  locally, sent again one at a time as they were). Plain, 28 failed again. With `strata_constrained` all 28 were answered
  (200, finish stop), none completed by the server: 1 token replaced in 23, 2 in 3, none in 2 (sampled at 0.2: no slip
  that time). All 735 structured schemas of Q4E and Q4H are ones the check holds. The cost of a repair, on the
  decisions sent twice in a row (the second plain send against the constrained one, the prompt cached both times):
  0.1-0.7 s plain, 0.2-0.8 s constrained, 0 to 0.2 s more an answer.
- **What a repair can mean:** the model's own logprob of the token put in, in the server's log: -0.07 to -4.3 for most;
  below -10 four times. Three were in `feelings` answers whose plain 502 was an `about` value outside its list (the
  model wanted a name the list does not have); the fourth was the first token of a `graph_records` answer. Such an
  answer is valid, but the value put in is the best of the allowed, not the model's choice. `strata_value_probs`
  beside it shows how forced it was (`top_logprobs` against `allowed_top_logprobs`).
- **In play (Q4O on p18, Q4P on p19; the trace's `fixed`, paired with storyaiapp's requests by schema name):**
  decisions had a repair in 3 of 276 answers (Q4O) and 1 of 274 (Q4P). The `graph` and `graph_records` steps had their
  first token replaced in nearly every answer in both runs (Q4O 18 of 21 with 1 and 2 with 2; Q4P 19 of 21 with 1),
  with the directive at the end (Q4O) and at the start (Q4P). One Q4P `graph_records` answer (seq 204, 6,922 prompt
  tokens) had 13 repairs: token 1, then 12 between tokens 183 and 232, then none until it reached its `max_tokens` of
  3,000 (finish `length`: storyaiapp's 502 at 22:32:03 PST). In Q4O the longest `graph_records` answer was 1,090
  tokens. Whether it repeated itself after the repairs cannot be read from counts; storyaiapp's saved answer shows it.

### Where the format directive goes (`strata_format_position`)

Why: storyaiapp's decisions now share their first two messages, `[system][situation]`, and differ in the questions
after them (Q4L: 203 of 253 decisions). Their reuse stayed at about 5%. The server adds a directive for a
`json_schema` answer ("OUTPUT FORMAT REQUIREMENT ... JSON Schema: {...}") to the end of the FIRST system message
(`terminal/serve/structured.py`, the published behaviour). Each decision has its own schema, so two decisions differ
from that point on, in front of the situation. Most pairs share 112 tokens: the effort header, storyai's system
message and the start of the directive. The prefix cache saves on its 256-token grid, so nothing of that is an entry.

- **Built (2026-12-06), opt-in per request:** `"strata_format_position": "end"` on `/v1/chat/completions` puts the
  directive at the end of the LAST message instead, when that is a user message (text, or a list of parts: one more
  text part). A last message that is not the user's (a prefilled answer, a tool result) keeps it in the first system
  message, as without the field. `"start"` or no field: the prompt is byte for byte as before. Any other value is a 400
  before anything is sent. The words of the directive do not change, only where they stand: after the questions.
- **What it can win, worked out from storyai's own requests (Q4L, Q4N), not measured on the card:** each decision
  rendered with the server's own template and Qwen4's tokenizer (`decision_prefix.py`, counts only). The cache entries
  of the earlier decisions are taken at their marks on the 256 grid, and none is dropped (the real cache drops some).

  | | Q4L | Q4N |
  |---|---|---|
  | Decisions (`:side`, effort none, `json_schema`) | 315 | 331 |
  | Right after one with the same first two messages | 135 | 150 |
  | Their shared tokens, today / at the end (mean) | 121 / 742 | 124 / 834 |
  | Their tokens from the previous one's entry, today / at the end | 0.4% / 30.6% | 0.5% / 29.9% |
  | All decisions, tokens from any earlier entry, today / at the end | 10.7% / 17.6% | 10.6% / 18.3% |
  | Decisions that resume from an entry, today / at the end | 104 / 171 | 112 / 189 |
  | Prompt reading saved a run at 0.32 ms a token | ~15 s | ~19 s |

  Today's 10.7% come mostly from an earlier decision with the same schema and other messages (Q4L: 74 of the 104
  resumes, 62,464 of their 71,680 tokens): the system message, the directive and the schema match. At the end, that
  match is lost and the situation's is won, which is larger. A situation that with the system message stays under 256
  tokens wins nothing (Q4L seq 8 to 9: 181 shared tokens).
- **The cost of reading:** from 2,379 `:side` decisions at effort none that did not wait, the first token comes at
  0.04 s plus 0.32 ms a token read (about 3,100 tokens a second).
- **Checked:** `terminal/serve/test_structured.py` (`FormatPosition`): two requests with the same first messages and
  different schemas share the system message and the situation; the directive follows the question; without the field
  and with "start" the prompt is the same as before; bad values are a 400 before the model loads; list parts, no system
  message, a prefilled last message. `structured.py` is now among the files the image copies (it was the published
  file, unchanged, until this).
- **Measured on the card (2026-12-06, image p18, Qwen4 on the RTX 4090, 16 GB prefix cache, cache empty after the
  start):** Q4L's decisions seq 18, 19, 20 sent one after another as captured, then the same three with `"end"`
  (`format_test.py`, counts and hashes only). As captured, 19 and 20 read their whole prompts (2,268 and 1,131 tokens):
  first token at 0.80 and 0.63 s. With `"end"` both resumed from the entry at 768 that 18 left: 0.60 and 0.30 s. Then
  seq 15 and 16 the same way: 16 read cold as captured (1.11 s in all), with `"end"` it resumed at 512 (0.81 s). The
  answers (temperature 0, `strata_constrained` and `strata_value_probs` on) were the same with and without the field
  in all five: equal hashes of the content, equal token counts, no replacement. Five decisions are not a measure of
  quality: storyaiapp compares its own.
- **In storyai's replay (Q4O, p18, 20:42-20:59 PST, storyai's own counts):** decisions reused 18% of their prompt
  tokens with the field, up from 4-8%. On its other structured calls the field cost them their match with the same
  step's call a turn earlier (the passing step 68% to 34%, the graph step 28% to 21%), so storyai sends it on decisions
  only.

### Tools kept in the prompt (`strata_keep_tools`)

Why: storyai's mind ends its tool rounds with a call that has no tools, so it answers instead of calling again, and its
repairs carry none. Qwen4's template writes "Reasoning effort is set to ..." and then the tool list in its own first
system turn (about 516 tokens for the mind's six tools). Without tools a prompt differs from the mind's own calls at
token 11, and every later token sits 516 tokens earlier, so no entry of those calls fits it, though the rest of the
conversation is the same. In Q4O the mind call seq 83 (22,723 tokens) resumed 17,920 tokens from the chapter warm-up,
but seq 90 and 96 (seq 83's 25 messages, the mind's answer and one more user message, no tools) resumed only 5,120 from
earlier calls without tools: they read 18,205 and 18,231 tokens, first token at 5.62 and 5.48 s. Q4O has 19 calls
without tools that go on from the messages of an earlier call with tools. `tool_choice: "none"` does not help: the
server takes the tools out of the prompt for it (the published behaviour, as the Responses route does).

- **Built (2026-12-06), opt-in per request:** `"strata_keep_tools": true` with tools and `"tool_choice": "none"` on
  `/v1/chat/completions` (`terminal/serve/keep_tools.py`). The prompt is rendered with the tools, as with
  `tool_choice: "auto"`. The reply still calls nothing: the opening of a call (`<tool_call>`, one token on Qwen4) is
  never taken, in the thinking or in the answer. When the model writes it, the server stops the engine, reads the
  model's 20 most likely tokens there (a one-token pass, the repair `strata_constrained` makes) and takes the most
  likely other one (greedy) or draws among them at the request's temperature. The end of the reply may take its place
  once the answer has text, not before (a reply that wanted to call does not end empty). After 32 refused openings, or
  when none of the 20 is another token, the reply ends there. The choice says `"strata_keep_tools": {"replaced": N}`;
  the trace's `fixed=N` counts them. The rest of the request sees no tools, as with `tool_choice: "none"` alone: the
  `response_format` directive does not speak of tools, and `strata_constrained` holds the answer to its schema (its
  repairs never pick the opening either). Without the field, or with another `tool_choice`, the request is as before; a
  value other than true or false is a 400, and so is the field with `strata_mcp`.
- **What it can win, worked out from storyai's Q4O requests, not measured on the card:** seq 90 and 96 sent with seq
  83's tools share all 22,723 tokens of seq 83, so both would resume from its entry at 22,528 instead of 5,120: 17,408
  tokens fewer to read each, about 5.4 s each at seq 90's own rate (3,240 tokens a second). Their prompts grow by the
  516 tokens of the tool list, which come from the cache.
- **Measured on the card (2026-12-06, image p19, Qwen4 on the RTX 4090, 16 GB prefix cache, empty after the start,
  phase 9 on):** Q4O's seq 83 sent with `max_tokens: 1` (as the warm-up), then seq 90 and 96 each as captured and
  with seq 83's tools kept (`keep_test.py`, counts and hashes only). As captured, seq 90 read all 23,325 tokens (first
  token at 7.54 s) and seq 96 resumed 5,120, as in Q4O (5.50 s). Kept, both resumed 22,528 from seq 83's entry: first
  token at 0.71 and 0.75 s; 3.5 and 3.0 s in all, against 11.0 and 9.1 s. The model wrote no call in either
  (`replaced` 0), and both answers ended with `stop`. Their texts differ from the captured ones, as the prompt does;
  storyaiapp judges them.
- **Measured in play (Q4P, 2026-12-06 22:23-22:39 PST, image p19, the same card and settings; the server's trace
  paired with storyaiapp's 423 captured requests by prompt length and head hashes, all 423 paired, counts only):**
  storyaiapp sent the field on her mind's final rounds and repairs, 8 calls. They resumed 95.8% of their 212,570 prompt
  tokens, first token at 0.06 to 0.69 s (median 0.61 s). In Q4O (p18) her mind's 22 calls without tools resumed 68.1%
  (median 2.08 s). The model wrote no call in any of the 8 (`fixed=0`, no repair line in the log). Her mind's calls
  with tools and the kept ones together resumed 91.3% of 975,072 tokens (Q4O: 81.1%); all of the run's calls 63.6% of
  2,263,365 (Q4O: 58.3%). Only the run's first mind call read cold (seq 9: 4,864 of 25,591 resumed, 6.26 s); after the
  chapter's warm-up the next mind call resumed 18,176 of 23,016. The cache was full from 22:29 on and then dropped 30 to
  50 entries a minute; 2 lookups lost their entry to a drop (1,024 tokens read again), and no save was refused.
- **Left in Q4P:** another step of the story session without tools (`max_tokens` 2012, 10 calls) shares all but its
  last two messages with the mind call before it. It resumes from its own call of the turn before: about 2,000 tokens
  read, first token at 0.7 to 1.4 s. On the first turn of a chapter there is none: seq 35 read 17,600 tokens (6.17 s)
  and seq 143 read 14,571 (4.24 s). Worked out from the requests, not measured: sent with the mind's tools kept, those
  two would read 2,244 and 2,031 tokens, and the other eight the same as now (`keep_whatif2.py`; its cache model gives
  the trace's own numbers for 13 of the 14 calls without tools, and the 14th resumed from the card test's entries). The
  step with `max_tokens` 1212 (4 calls) would read more with the tools (seq 96: 7,264 against 6,492 tokens).
- **Not known yet:** how often the model writes a call when it sees the tools and may make none: 0 in 10 calls so far
  (2 on the card, 8 in Q4P), too few to call it rare. What a refused call does to its answer is unknown, because none
  has been refused yet. storyaiapp compares its answers. A refusal costs the one-token pass and the next pass's
  read of the tokens after the entry (on the card, `strata_constrained`'s repairs cost 0 to 0.2 s an answer).
- **Checked:** `terminal/serve/test_keep_tools.py`: the prompt is the one with the tools offered, token for token;
  without the field (or false) `tool_choice: "none"` takes them out as before; with `"auto"` the field does nothing; a
  call after some text is refused and the reply goes on with the model's next most likely token (one greedy one-token
  pass); after text the end may take its place, before any text it may not; a call in the thinking is refused too; the
  count rides on the last streamed chunk; with `strata_constrained` the schema still holds and a call opening inside a
  string is refused; bad values and `strata_mcp` are a 400 before the engine is asked. `constrained.py`'s repair pass is
  now a function both use (`probe`), with the same tests passing.

### The thinking's report (`strata_thinking`)

Why: storyaiapp saw the narrator's plan run on into its reply once in 34 turns (budget 700) and wants to know when a
budget cut the thinking. At the budget the server closes the thinking itself: it adds a wrap-up ("I have thought about
this long enough; time to give my answer." and `</think>`, 18 tokens on Qwen4) and lets the model answer from there.
Nothing in the response said so. `usage.completion_tokens_details.reasoning_tokens` counts the thinking with the
wrap-up, but the budget the server applies is not always the request's: without a budget of its own and with
`max_tokens` from 1024 on, the server sets one so the answer keeps a quarter of `max_tokens`, at least 512 and at most
half ("answer room"); a budget that leaves the answer less is cut down the same way. In Q4P (the server's log paired
with the 423 requests, counts only) the budget closed the thinking far more often than the run-on shows:

| Calls (Q4P) | Budget | `max_tokens` | Thinking closed by the budget |
|---|---|---|---|
| The narrator, effort low | 700 | 1,900 | 12 of 14 |
| The story step after the mind, effort medium | 512 | 2,012 | 10 of 10 |
| Her mind, effort medium | 1,536 | 2,636 | 4 of 30 |
| The narrator, effort low | 512 | 1,536 | 2 of 7 |
| The narrator, effort low | 1,024 | 2,048 | 1 of 4 |
| Side calls at effort low, no budget of their own | 536 (the answer room's) | 1,048 | 1 of 8 |

- **Built (2026-12-08), opt-in per request:** `"strata_thinking": true` on `/v1/chat/completions` adds
  `"strata_thinking": {"tokens": N, "budget": B, "ended": E}` to the choice (on the last chunk when streamed,
  `terminal/serve/thinking_report.py`). `tokens` is the count `reasoning_tokens` gives. `budget` is the budget the
  server applied, after its own changes (null: none). `ended` is `"model"` (the model closed its thinking),
  `"budget"` (the server closed it at the budget, and the model answered after the wrap-up), `"unfinished"` (the reply
  ended inside the thinking: `max_tokens`, a stop, a cancel) or null (no thinking). Only counts. Without the field, or
  with false, the response is as before; another value is a 400 before the engine is asked. Not taken by
  `/v1/responses` or `/v1/messages`.
- **Checked:** `terminal/serve/test_thinking_report.py`: no key without the field; the model closing its thinking;
  the budget closing it (the reply and the usage the same as without the field); a budget never reached; a budget the
  server cut down to fit `max_tokens` and the answer room's budget, each reported as applied; a reply ending inside
  its thinking; no thinking; streamed; bad values.
- **Measured on the card (2026-12-08, image p20, serving since 10:29 PST, Qwen4 on the RTX 4090, phase 9 on):** a
  neutral prompt at effort low, temperature 0 (`thinking_test.py`, counts and hashes only). With a budget of 64 the
  report said `{"tokens": 81, "budget": 64, "ended": "budget"}`: on Qwen4 a closed thinking counts its budget and 17
  tokens of the wrap-up. The same request without the field gave the same answer (equal hash, 253 tokens) and no key.
  With a budget of 1,000 the model closed its thinking at 114 tokens (`"model"`); without a budget and with
  `max_tokens` 1,100 the report gave the answer room's 588. Streamed, the report came once, on the last chunk. Effort
  none: 0 tokens, `ended` null. `max_tokens` 40: `"unfinished"`, finish `length`. `"yes"`: a 400.

### A fourth slot, uneven slots and two requests at once on Qwen4 (storyaiapp's questions, 2026-12-08)

From the engine's own start lines (p19, RTX 4090, Balanced, 3 slots of 49,152, int8 KV) and its source; nothing here
was measured with 4 slots.

- **The KV cache is not reserved per slot.** Each slot has its own pools, reserved only as address space for the full
  context; card memory is mapped as far as the slot's prompt and answer reach, 10.9 KiB a token (0.51 GiB for a full
  slot, the start line's "0.51 GiB mapped ... virtual"). Each step of growth takes the coldest experts off the card
  into pinned RAM ("KV grows to N cells ... taken from the experts"); a slot's new context gives them back. A slot
  holding a 4,000-token check maps about 43 MiB, one holding a 25,000-token narrator prompt about 266 MiB.
- **A fourth slot's fixed cost on the card:** its recurrent state, 193 MiB (the start line's 579.5 MiB for 3), and
  the 300 MiB the engine keeps free for each slot beyond the first when the MTP drafter is on (`q4_mtp_reserve.hpp`:
  1,747 MiB at 3 slots, 2,047 at 4). About 0.5 GiB, taken from the experts on the card: 17,376 of 18,640 MiB today
  (92.2%), about 16,880 (90.6%) with 4. How much slower that makes each reply is not measured.
- **The context per slot is a ceiling, not an allocation.** Keeping the total fixed (4 slots of 36,864) saves only
  the drafter's 17 MiB. The engine takes one `--max-ctx` for every slot: uneven slots do not exist, and with memory
  following each slot's own tokens they would change only the longest prompt a slot accepts.
- **What a fourth slot could save:** in Q4P, 20 of 423 requests waited for a free slot, 19.5 s in all (19 of them
  side calls at effort none, waiting 0.01 to 5.3 s; one story call 5.1 s). Strata's own rule (`qwen4_family.parallel_default`, computed,
  not measured) gives 4 slots on a 24 GB card up to 40K a slot and 3 from 44K, because it counts every slot's full KV.
- **Two at once against three (storyaiapp's 350-word test: 94, 94 and 123 words a second in all):** a request alone
  takes the single-request path with the MTP drafter, about 160 tok/s (phase 8: 154 to 205). With two or more at once
  the drafter stops (the engine drafts only for the single request) and each request is a row of a batch step: one row
  alone in a batch slot makes about 100 tok/s (phase 8), so two rows at half the solo speed each are about 1.6 times
  one row. The batch's gain over one row and the drafter's gain over one row are about the same, so two at once break
  even. Three rows go past the drafter: 1.31 times in storyaiapp's test. Every row picks its own experts, so a batch
  step reads more experts with each row, and some of them sit in RAM (7.8%); a step costs more with each row than it
  would on a dense model. Two at once batching like three needs the drafter in batch steps (problem 8 below; the
  engine refuses a draft window in a batch step today).

### Drafting beside other requests on Qwen4 (problem 8): built on a branch, measured on the card and in a Hollow Pass run

Written 2026-12-08 from reading the code (unconfirmed static analysis; nothing built or measured).

- **Why the drafter stops.** The engine was built with one drafter for one sequence:
  - `q4_serve_batch.hpp`: "MTP (when loaded) runs for the single request only (the drafter holds one sequence)". The
    single request's path (GEN) runs only while no batch slot decodes.
  - `q4_engine.cu`, `forward_spec`: "speculative windows run in slot 0 only". `forward_batch` refuses to run while
    a window is open.
  - `q4_mixers_fn.cu`: "slots 1.. need no verify buffers (MTP runs in slot 0 only)". A draft that turns out wrong has
    to be undone. The 30 recurrent (GDN) layers keep a running state, not a list of tokens, so undoing means keeping
    the state from before the draft. Only slot 0 has the buffers for that. The 10 attention layers also have to take
    back the indexer's tail (`q4_attn.hpp`).
- **The model to copy.** Strata's main engine has `--batch-mtp` (`BATCHING.md`). Each slot gets a drafter that
  shares the solo drafter's weights and owns only its K/V ring and buffers (about 50 MiB each there). A batch step
  carries two rows per slot, its token and one proposal. The slot keeps one or two tokens.
- **What it would take here:**
  1. A drafter state per slot: the MTP layer's K/V ring and hidden buffers, with the weights shared.
  2. Verify buffers per slot in the GDN and attention layers, sized for a two-row window, not the solo path's wide
     windows.
  3. A batch step whose rows are each slot's token plus its proposal. The projections run once over all rows (as
     today); the recurrences run per slot over two steps and keep the state after the first.
  4. A commit per slot (keep one or two tokens), then a drafter refresh per slot.
  5. The serve loop's batch step writes one or two `BT` tokens per slot. Logprobs, the prefix cache's saves (which
     refuse an open window) and the slot hand-back of phases 8 and 9 have to agree with it.
  6. The memory reserve (`q4_mtp_reserve.hpp`) grows per slot, taken from the experts on the card.
- **The gain is not certain.** On the main engine `--batch-mtp` measured +15% (2 RTX 3080, two streams, experts not
  all on the cards), +31-39% (RTX PRO 5000, one card, 2-4 clients) and -22% (2 R9700, every expert on the cards).
  Each proposal row picks its own experts, so a step reads more of them. Our acceptance also differs by kind: about
  half at temperature 0.7 on prose, three quarters on a plan at temperature 0 (p23's first readings).
- **How to measure it.** storyaiapp's 350-word test with one, two and three at once (94, 94 and 123 words a second
  today), and a replay's turn times. It would pay where two requests overlap. Phases 8 and 9, which move a lone
  request back to the drafter, would matter less.
- **Size.** A large engine change: CUDA kernels in the batch path, the recurrent layers' verify, the serve loop, and
  the HIP build if it is kept. Worth building only if storyaiapp's overlaps or a two-slot coding container
  (`CODING_CONTAINER_PLAN.md`) show the time is there.
- **An estimate for two writers on this card (not measured).** storyaiapp's 350-word test gives the batch step's cost:
  one row about 10 ms (100 tok/s), two rows about 12.5 ms (94 words/s in all, the same as one drafted request), three
  rows about 14.3 ms (123 words/s). About 1.8 ms more for each row, so two writers with one proposal each (four rows)
  would take about 16 ms a step and keep 2 × (1 + p) tokens, p being the share of proposals kept (0.6 on prose, above
  0.9 on decisions): about 200 to 245 tok/s in all, each writer about 100 to 120. One request alone with the drafter
  makes 160 to 190 today. So about +15 to +30% in all, each call slower. A read beside a writer is a separate cost
  that this does not touch (below).
- **Built on branch `q4-batch-mtp`, 2026-12-09 (Q4-BMTP; measured on the RTX 4090; served with it on since
  2026-12-09 18:28:49 PST, image p26).** Off unless
  `STRATA_Q4_BATCH_MTP=1` or `--batch-mtp`, with the drafter and `--parallel` 2 or more. When it is off the engine
  allocates nothing more and the batch step is the same as before. It drafts only while at most
  `STRATA_Q4_BATCH_MTP_MAX` requests decode at once (default 2). With more, the step is the plain one. The three slots
  stay; the setting only says when the drafter helps. What it does:
  - Every slot gets verify buffers in its recurrent and attention layers (about 38 MiB a slot, in the state arena
    before the experts), a PLE history snapshot, and its own drafter K/V (about 68 MiB a slot at 48K, added to the
    VRAM reserve: `q4_bmtp_reserve_mib`).
  - Every prompt chunk a slot reads also goes through that slot's drafter. The prompt's last row waits for the first
    token, then gives the first proposal.
  - A decode step is one pass over each decoding slot's pending token plus its one proposal
    (`forward_verify_segments`). Greedy keeps the proposal when the target picks it. Sampled uses the same lossless
    rejection sampling as the single request (`spec_accept_sampled_host`). The commit keeps one or two tokens per slot
    (`verify_segments_commit`: the GDN commit, the attention rollback, the PLE replay). Then one drafter pass over every
    continuing slot's kept rows gives the next proposals. With one proposal the drafter only ever reads true rows, so it
    needs no rollback.
  - `BT` lines carry one or two tokens a step; each LP line comes from the row its token was decided from. `BDONE`
    adds `drafts=<checked>:<kept>`, which the server already reads, and INFO says `batch_mtp=1`.
  - Limits: a slot resumed from the prefix cache keeps whatever its drafter K/V held before, which can be another
    conversation's rows. That costs draft quality, never tokens (the target checks every proposal). A prompt read as BCO
    gives no first proposal. The batch step runs eagerly (no CUDA graph), as `forward_segments` does.
  - **Measured 2026-12-09** on the RTX 4090 (engine 0.1.78-local, `--parallel 3`, 48K context, int8 KV,
    `SOLO_AGAIN=1`, `LP_SPEC=1`). The requests are my own neutral 350-word story prompts, 500 tokens each
    (`ignore_eos`), started together, two rounds each. Throughput in all, tok/s:

    | at once | p24 (as served) | p25 (drafting at any count) | p26 (drafting at 2 or fewer) |
    |---|---|---|---|
    | 1, temperature 0 | 168 | 165-168 | 166-167 |
    | 2, temperature 0 | 132-137 | 152 | 152-156 |
    | 2, temperature 0.7 | 130-132 | 142-144 | 145-147 |
    | 2, logprobs | 121 | 133 | 136 |
    | 2, frequency penalty 0.5 | 129-131 | 148 | 145 |
    | 3, temperature 0 | 181-185 | 155 | 176-183 |
    | 3, temperature 0.7 | 170-174 | 145-150 | 172-173 |

    p24 is the repeat taken right after p26, on the same day (a first p24 run before the switch gave 119-129 for two
    and 166-175 for three: about 8% varies between starts). So: two at once +11 to +15%, three at once and one alone
    unchanged. A lone request takes the single-request path either way. A request in a batch slot that decodes alone
    (while another slot reads its prompt, or after its hand-backs) drafts in the batch step too: one is at most the cap.
  - Why three at once lost with drafting: a step of six rows reads more experts, and the switch keeps 116-164 fewer
    experts on the card (9,262 against 9,378-9,426; the slots' buffers and drafter states). The segment pass also
    runs each slot's recurrent layers one slot after another.
  - Kept proposals: about 55% at temperature 0 on prose (for example 169 of 309 in one request), close to the single
    request's 52% (221 of 427).
  - Tokens: batched requests at temperature 0 do not repeat exactly even on p24 (its two rounds part at characters
    379-534: which rows share a step changes the arithmetic). Where p26's batch mix matched one of p24's runs, the
    output was the same: with logprobs all 491 tokens identical and every logprob within 0.0001, and with the
    frequency penalty all 412 tokens identical. Every logprob line on p25/p26 has the chosen token on top at temperature 0.
    The lone request was identical in all images.
  - A storyaiapp run, with its long prompts and slots resumed from the prefix cache: H5 below.
  - **How much of storyaiapp's work it could touch (Q7A and Q7B, 2026-12-09, p26 with it off, from the trace).**
    1,106 requests after my test (the two runs and the start of a probe; the server log has no times) made 264,270
    tokens: 249,608 (94.5%) on the single-request path with the drafter (phases 8 and 9), 1,985 in a batch slot
    alone, and 3,477 (1.3%, 17 requests) in a batch slot beside another request. Only those last ones would draft:
    at 134 against 153 tok/s in all, about 3 s over both runs. Gull Rock has no cast; storyaiapp says requests
    overlap in stories with a cast (her mind beside the cast's minds) and for the storyteller beside the steps after
    a reply. So: leave it off, and read `beside=` from a Hollow Pass run with it off before deciding.
  - **Hollow Pass, H4 (2026-12-09 14:08:30 to 14:32:41 PST, p26 with it off, fresh from the start, with its cast).**
    Traces 4439 to 5062 of the log (after storyaiapp's probe, before the graph rebuild): 624 requests, 189,675 tokens.
    127,780 (67.4%) on the single-request path, 13,174 (6.9%) in a batch slot alone, 45,990 (24.2%, 111 requests) in
    a batch slot beside another request. Decode speed from the `done` line after each trace (requests of 20 tokens or
    more): single-request path 190.5 tok/s (316 requests), batch slot mostly beside another 65.5 tok/s (88 requests,
    790 s), batch slot mostly alone 93.6 tok/s (37 requests, 103 s). If every token beside another were two at once,
    drafting would save about 43 to 54 s of the 24 minutes (134 or 132 against 153 or 156 tok/s in all); less where
    three decode at once (no drafting there). The A/B: the same story fresh with `STRATA_Q4_BATCH_MTP=1`, the same
    image, compared on these three speeds and `drafts=`.
  - **Hollow Pass, H5 (2026-12-09 18:33:58 to 18:57:05 PST, p26 with it on, `BATCH_MTP_MAX=2`, otherwise as H4).**
    Traces 6214 to 6843, all of them session `e125a6bb08111b43` (storyaiapp's playthrough). H4 is its own session too
    (595 of its 624, the rest are side calls). Measured the same way as H4:

    | | H4 (off) | H5 (on) |
    |---|---|---|
    | requests, tokens | 624, 189,675 | 630, 177,731 |
    | single-request path: share, speed | 67.4%, 190.5 tok/s | 75.7%, 186.8 tok/s |
    | batch slot alone: share, speed | 6.9%, 93.6 tok/s | 3.9%, 126.7 tok/s |
    | batch slot beside another: share, speed | 24.2%, 65.5 tok/s | 17.5%, 77.7 tok/s |
    | drafts kept, beside another | none | 8,503 of 12,461 (68%) |

    The speeds are per request, from the `done` lines (requests of 20 tokens or more; "beside" counts requests with more
    tokens beside another than alone: 88 and 60). Two requests beside each other: 131 against 155 tok/s in all, as in
    the 350-word test (132-137 against 152-156). A batch slot alone, +35%: it drafts now (above). The single-request
    path, -2%: its kept share fell from 76% to 73% (a different story, other text), and the 350-word test's lone request
    lost at most 1% (168 against 166-167) to the experts that the slots' buffers take.
  - What it saved in H5, from those speeds: beside another, 31,165 tokens at 131 against 155 tok/s in all, about 37 s;
    a slot alone, 6,960 tokens at 93.6 against 126.7, about 19 s; the single-request path at most about 7 s lost. So
    about 50 s of the 23 minutes (3 to 4%). The wall clocks (24 min 11 s and 23 min 7 s) are two different stories and
    show none of this by themselves.
  - Prompt reading did not change: on the single-request path 3,013 and 3,004 tok/s (requests with 2,000 fresh tokens
    or more), in a batch slot 1,999 and 1,931. First tokens took 448 s in all against 400 s because H5 read more fresh
    prompt (976,672 tokens against 917,631).
  - No error in the engine log since the start. 628 requests stopped on their own; two ended on the single-request
    path, outside the batch step: a storyteller reply the client dropped after 3,584 tokens (sent again, 2,908 tokens;
    storyaiapp's streaming check stopped a draft whose first lines were in the wrong tense) and H5's last side call,
    cancelled at 439 tokens.

### Reading the next prompt while one call writes (storyaiapp's question, 2026-12-08)

storyaiapp asked whether the next call's prompt could be read in the gaps while a lone call writes with the drafter.
From phase 7's measurements and Q6O's trace (counts only); nothing was built.

- **The card takes turns; it does not run both at once.** Phase 7 shows it: each decode step given to the answer
  during a 13,098-token read (51 chunks) made the read about 9 ms longer (5.7 s at K = 1, 7.1 s at K = 4, 9.05 s at
  K = 8), and one decode step alone is about 10 ms. Reading in the gaps changes who waits, not the total. The writer
  keeps the drafter's speed only if the read waits, which is today's order. The host's part of each drafted window
  (the accept on the host) leaves short gaps, far shorter than a chunk (50 to 120 ms).
- **What could gain: the writer's window inside the chunk's pass.** A pass of 256 prompt rows costs about the same
  with a few more rows, so the writer would get its window (about 15 ms) for free in each chunk, and write at about 20
  to 55 tok/s during the read. Ceiling for Q6O: 1,034,345 prompt tokens read, about 4,040 chunks, so at most about
  60 s, and only for reads with a writer beside them (few, one at a time). It needs the drafter in batch passes:
  most of problem 8's work.
- **The bigger lever is reading less (Q6O, lanes off).** All calls read 1,034,345 prompt tokens, first tokens 361.7 s
  in all. The decisions (324 calls) read 598,212 (77.1% of their prompts), first tokens 201.7 s: about 3,000 tok/s,
  so every 100,000 tokens not read saves about 34 s. Of the 270 decisions with prompts of 1,024 tokens or more, 153
  start unlike every earlier request of the run within their first 1,024 tokens. The closest earlier request shares a
  median 573 characters with each (quartiles 249 and 2,213), 7% of the prompt; the first difference is in a user
  message (message 1 in 99, message 2 in 53, the system message in 1), the tools are the same in all 153. Where the
  start matched, the prefix cache gave it back: 114 of the other 117 reused 1,024 tokens or more. Putting what stays
  the same from call to call first and what changes last is storyaiapp's choice.
- **storyaiapp did it (its issue 062, 2026-12-09, on p26 with batch drafting off; storyaiapp's numbers).** Q7A
  (option lists repeated, 13:24:45 to 13:42:29 PST) against Q7B (each list once, 13:42:29 to 13:59:10): fresh
  decision prompt tokens per call 1,651 to 1,359 (-18%), over the run 663,569 to 451,364 (402 and 332 calls, which
  differ by the replies). The checks' time per turn fell from 26.7 s to 19.4 s, with about the same findings.

### Qwen4 on the main engine (0.2.35, branch `local-qwen4-main`, 2026-12-19)

Strata 0.2.34 removed strata-q4-lite. Every Qwen4-35B-A3B tier now runs on the main `strata` engine: the dense half is
converted once at install, and the routed experts are read in place from the `.strata` file. The fork's q4-lite engine,
and every switch it had (`STRATA_Q4_*`), is gone with it. Branch `local-qwen4-main` starts at v0.2.35 (1503ce9f3). It
carries the fork's server features, and two engine switches where the numbers called for them. The rule was to use
upstream's own way where it is as good, and to port or add only where it is not.

- **The test setup.** Container `strata_qwen4_main` (compose project `strata-qwen4-main`, port 8091, data volume
  `strata-qwen4-main-data`). The image `localhost/strata-qwen4-main:0.2.35-fork-e1` is the published
  `0.2.35-cuda13` image (by digest), plus jsonschema, the fork's server files, and the fork's build of the main engine
  for Qwen4: 0.1.85, sm_89, installed as a local package beside the published 0.1.84 and pinned. The model is read
  from the `llm-models` volume, mounted read-only; the data volume holds links to it, never a copy. p29 stays as it
  was, and is the way back.
- **Memory.** The main engine at start: 9,698 of 10,240 experts on the card (17.44 GiB), 2,270 more in page-locked RAM
  (3.18 GiB), about 9.8 GB resident in all. p29 used about 40 GB, because q4-lite held the 21.8 GB PLE file in RAM
  and its prefix cache took 16 GiB.
- **What came over, and how** (one feature at a time):
  - The prefix cache: the main engine's conversation cache. Every slot reads from it, since a batch admission reads
    its prompt there and then copies the state into its slot. One gap: Qwen4's template writes the reasoning effort as
    its own first system turn, about ten tokens in. The engine looks for the end of the system prompt at the first
    turn boundary, and so never kept a root there for Qwen4. The fork's `STRATA_CACHE_ROOT_PAST_LEAD=1` skips such a
    short lead turn.
  - Batch drafting: upstream's `--batch-mtp` (`STRATA_BATCH_MTP=1`). Upstream ships it off: "did not help when every
    expert is in VRAM". On this card it helps (table below).
  - Logprobs past the first token of a batch slot: the fork's `STRATA_BT_LOGPROBS=1`. A slot's later tokens carry
    their logprobs on their `BT` lines, from each token's own window row, drafts included. INFO says
    `bt_logprobs=1`, and the server then takes `logprobs`, `top_logprobs` and `strata_value_probs` with
    `--parallel`. Without it, upstream refuses them past `max_tokens` 1.
  - The thinking budget's hold: upstream's own (READY says `hold holdb`).
  - Phases 8 and 9 (a lone request back to the drafter): not carried over. They were built because q4-lite ran a lone
    request in slot 0 with no slot cache. The main engine keeps a slot cache, has its own move back (`back=` in the
    trace, at most twice a request), and with batch drafting a slot drafts too.
  - Phase 9b's session wait: carried over. `STRATA_SESSION_WAIT_CONTINUES` now counts the conversation cache
    (INFO `conversation_cache_mib`) as well as q4-lite's prefix cache.
  - Decode steps beside a background read (phase 7): upstream's `--prefill-yield-tokens`, off as shipped. Not
    measured yet.
  - Dropped with q4-lite: `slot_ckpt.py`, `q4_metrics.py`, the solo moves from slot 0, and phase 7's background key.
- **Measured on the RTX 4090** (Qwen4-35B-A3B Balanced, `--parallel 3`, 2026-12-19; neutral prompts, temperature 0
  unless said, 500 tokens each; one run each). "Main" is the published 0.1.84 engine; "fork" is 0.1.85-local with
  both switches, batch drafting and the 9b wait on.

  | | p29 (q4-lite, served) | main, batch drafting off | main, on | fork |
  |---|---|---|---|---|
  | alone, tok/s | 164 | 170 | 189 | 190 |
  | two at once, in all | 150 | 160 | 238 | 222 |
  | three at once, in all | 178 | 215 | 266 | 279 |
  | three at once, temperature 0.7 | 172–174 | 196 | 270 | 263 |
  | logprobs alone / two at once | 141 / 132 | refused | refused | 158 / 185 |
  | 27,185-token system prompt, 2nd question: first token | 0.09 s | 1.80 s | – | 0.15 s |
  | … three questions at once: first tokens | 0.10–0.52 s | 1.7 / 3.7 / 5.6 s | – | 0.15 / 0.50 / 0.81 s |
  | a session's long call (1,500 tokens) | 9.6–10.5 s | 12.2–14.6 s | 9.1 s | 8.6–9.4 s |
  | … its four short calls, in all | 1.1 s | first alone 5.4 s | first alone 5.4 s | 0.82–0.87 s |

  - The logprobs are right. At temperature 0, 1,433 tokens over three requests were each their own row's top pick,
    with a logprob equal to the top entry; a wrong row would break that at once. The entries spell the reply exactly.
    One entry is missing per reply: an invisible end token, as on p29 (491 entries for 492 tokens).
  - The default path is unchanged: temperature-0 texts alone and three at once are byte for byte the published
    engine's. Two at once differs between two runs even without logprobs: that is the batch's own variation.
  - `strata_value_probs` beside a busy slot: two structured answers took 0.7 and 0.8 s, with three value entries each.
  - With the root, the 2nd question reuses 27,164 tokens. Without it, the cache kept only its every-16,384-token
    checkpoint, and 10,802 tokens were read again.
- **The whole check (2026-12-19, at 0a90d2eac, the same containers as on 2026-12-11).**
  - py-tests: 1 failed of 6,981 (`kv_streaming_wanted`, as on upstream main).
  - py-serve: 1 failed of 3,186. Upstream's test pins `pick_slot`'s parameters, and the fork's sessions add two; the
    test now expects them (d5baac4bd).
  - py-tools: 3 failed of 2,909. Two fail the same way on upstream main (SYCL's `/work` mount, the bench's
    redaction). The third wanted the two new switches in the settings register, committed after (ef3e76ef2).
  - Passed: host typecheck, tests (2,784) and build; cmake-cpu (540 targets, 230 tests, none failed); snapshot;
    docs; app-gate.
  - cuda-compile (the Flash-Next `strata`, sm_89 only) passed in 237 s. hip-compile and cmake-metal did not run (no
    ROCm, no Mac). py-optional did not run (torch).
- **storyaiapp's first run (2026-12-19, 15:36 to 15:58 PST).** 14 turns in 1,090 s against 1,365 s on p29 (20% less);
  four 502s, all repaired by storyai; no 400s; 430 requests, no request waited for a slot (so a 4th slot would not
  help). New tokens read were 40.9% of prompt tokens, against 54.4% on p29 over five days, and drafts accepted 59.2%
  against 67.2%. The storyteller and the graph checks reused 0 tokens.
- **Why they reused 0: pins fill the conversation cache.** storyai sends `strata_prefix` from several clients; each
  becomes the engine's `pin=N`. A parked conversation holding a pinned checkpoint is never evicted (`make_room` and
  `drop_oldest` in `conversation_cache.hpp` skip it), and "one pinned prefix at a time" holds only inside one
  conversation, so pins from different conversations pile up. The cache keeps 4 conversations by default
  (`--conversation-cache-slots`). Once 4 pinned ones were parked, every later park was refused ("skip parking
  (snapshot N MiB exceeds available budget)", 236 times in storyai's run) with 1.6 to 1.9 GB of the 12,800 MiB
  used, and nothing new was ever parked again. Requests then reused only the conversation still in the engine.
  My test calls after the run (no pins) found the same: 48 calls, 0 parked, 42 refused.
- **The conversation cache with storyai's calls (2026-12-19, RTX 4090, `m_mix.py`).** Neutral text in storyai's
  shapes, one call at a time, 6 turns of 8 calls: a narrator (6.5k-token system, growing user), a storyteller pair (the
  second extends the first), three checks (each its own 1.2k-token system, a 5.8k-token user), an exact repeat of
  the first check, and a mind call (4k-token system). Turns 2 to 6, 40 calls, 233,018 prompt tokens. Each config on a
  fresh engine, except A (the engine after storyai's run, cache already locked):

  | Config | Cached | Prompt reading | Wall, all calls |
  |---|---|---|---|
  | A: as shipped (4 conversations, root at 2,048 tokens) | 7% | 37.5 s | 43.0 s |
  | B: `conversation-cache-slots=64` | 44% | 29.1 s | 34.2 s |
  | C: B and `prompt-cache-root=1024` | 54% | 29.8 s | 34.8 s |

  - B: the narrator reuses its 6,457-token system (79%), the mind call its 3,867 (90%), the check repeat all of it.
    The first storyteller call and the checks still read everything: their system prompts are under 2,048 tokens,
    so no root is kept.
  - C: those get a root too (1,433 and 1,180 tokens), but read no faster: the extra checkpoint and borrow cost about
    what they save. It also parks more (10.4 GB against 8.8 GB after 48 calls). Not kept.
  - 64 places do not cure the pins, they only give room: pinned conversations still never leave, so a long session
    can fill 64 places or the 12,800 MiB budget and lock again.
- **Decode steps (`m_dstep.py`).** One streamed reply of 1,500 tokens; 3 s in, a fresh 19,567-token prompt beside it.

  | `prefill-yield-tokens` | Longest pause in the reply | Read call's first token |
  |---|---|---|
  | off (as shipped), two runs | 0.95 s, 1.08 s | 4.20 s, 4.38 s |
  | 1024, two runs | 0.41 s, 0.36 s | 4.62 s, 4.62 s |

- **From 16:24 PST:** B plus `prefill-yield-tokens=1024` served. `--set` values are saved in the volume's launch
  preset and come back on every start; `prompt-cache-root=off` removed C's.
- **storyai's pins (its answers, 2026-12-19).** Only two kinds pinned in that run, 45 calls: the narrator (all but its
  last message; the kept notes and a 3-passage window change every turn, so each turn's pin is new and dead after the
  turn) and the mind (its pinned part grows by one message a turn). About two places a turn stay pinned for good;
  stories are meant to run to thousands of turns, so 64 places would fill too.
- **Image e2: pinned conversations leave like any other (`STRATA_CACHE_PIN_EVICT=1`, 86c15f0a5).** With the switch,
  the oldest parked conversation leaves when room is needed, pinned or not; the donor a running request borrows from
  stays. Off, nothing changes. Upstream only ever keeps "one pin at a time" inside one conversation, and a conversation
  that borrowed a pinned prefix carries a copy of the pin, so pins spread. `conversation_cache_test` covers the lock
  (off), oldest-first (on) and the guarded donor. Measured on the card (2026-12-19, `m_pinlock.py`: 70 conversations
  of 1,664 tokens, each pinning its system prompt, 64 places):

  | | Switch off | Switch on |
  |---|---|---|
  | Refused parks | 15 (once 60 conversations filled the 12,800 MiB) | 0 |
  | Pinned conversations that left | 0 | 23, the oldest first |
  | The last 5 pinned, asked again | 0 cached | 1,647 cached each |
  | The first 3 pinned, asked again | 1,647 cached (kept for good) | 0 (gone) |

  The mixed calls (`m_mix.py`) on e2 cache 44% as config B did, prompt reading 25.6 s.
- **The narrator's calls within a turn (`m_narr.py`, as storyai sends them; 6 messages, ~10k tokens before the last).**

  | Call | No pin | Pin | No pin, message mark |
  |---|---|---|---|
  | Reserve draft, sent at the first draft's first piece | 10,075 of 10,079, 22 ms | 10,075, 27 ms | 10,075, 20 ms |
  | Retry, last message lengthened | 6,448, 671 ms | 10,053, 105 ms | 10,053, 184 ms |
  | Repair, the draft and a fix request appended | 10,075, 298 ms | 10,079, 221 ms | 10,075, 287 ms |
  | Another last message | 6,448, 704 ms | 10,053, 68 ms | 10,053, 211 ms |

  The reserve draft reuses the running draft's prompt without a pin. Without a pin or the mark, a changed last message
  reuses only the system prompt's root. The message mark (`STRATA_CACHE_MESSAGE_BOUNDARY=1`, upstream's opt-in: a
  checkpoint at the start of the last message when at least 8,192 tokens come before it) covers that without a pin;
  the mixed calls read no slower with it (25.2 vs 25.6 s).
- **Four slots (`m_slots.py`, 500 tokens each, temperature 0.7, two rounds).**

  | At once | 3 slots: in all (each) | 4 slots: in all (each) |
  |---|---|---|
  | 1 | 155-168 tok/s | 148-167 tok/s |
  | 2 | 200-238 (106-127) | 196-244 (102-128) |
  | 3 | 248-261 (85-95) | 258-273 (87-97) |
  | 4 | 237-241; the 4th waits 5.0-5.2 s | 283-299 (74-81); all start within 0.51 s |

  One to three at once are within the rounds' spread. storyai's first run had no slot waits, but its next sends
  sessions and reserve drafts as the play page does.
- **Serving since 17:19 PST:** image e2, `STRATA_CACHE_PIN_EVICT=1`, 4 slots, `STRATA_SET` =
  `conversation-cache-slots=64 prefill-yield-tokens=1024 STRATA_CACHE_MESSAGE_BOUNDARY=1` (the compose defaults).
- **storyaiapp's run on e2 (17:25 to 17:51 PST), the server's side.** 417 requests: no park refused (236 in the
  afternoon run); the cache filled to 64 conversations and 12.85 GB and then let the oldest go (301, 12 of them
  pinned); no slot wait; the 4th slot was used 9 times; 41.3% of prompt tokens reused; drafts accepted 60.4%.
  storyai's fingerprints show the storyteller's and the checks' content is new each call.
- **The whole check (2026-12-19, at fcafc4802, the same containers).** py-tests: 1 failed (`kv_streaming_wanted`, as
  on upstream main). py-tools: 2 failed (SYCL's `/work` mount, the bench's redaction, as on upstream main). Passed:
  py-serve, snapshot, host (2,784 tests), cmake-cpu (230 tests), docs, app-gate (7). cuda-compile (the Flash-Next
  `strata`, sm_89) passed in 74 s; no warning from the new lines. hip-compile, cmake-metal and py-optional did not
  run (no ROCm, no Mac, no torch).
- **Not done yet.** The conversation cache's size (12,800 MiB as shipped against p29's 16 GiB: about 60 small
  conversations fit, ~219 MB each); keeping the PLE file in RAM (`--ple-io`). Requests at different effort levels
  still share no prefix: the effort comes first in Qwen4's template, as it did on p29.

### Flash-Next on 0.2.35 (branch `local-flash-next-main`, 2026-12-19)

The question: does Qwen3.8-Flash-Next run faster on 0.2.35 than on strata_latest, a from-source build of 0.2.13
(engine 0.1.59.1)? Reading the code says not much is new for Flash-Next. The conversation cache, its pins, the
message mark and batch drafting were already in 0.2.13; `prefill-yield-tokens` is new. The sampling bug fixed in
1e5070f73 came in 0.2.20, so 0.2.13 never had it. The measurement will decide.

- **The test container, `strata_flashnext_main`** (`docker-compose.flashnext-main.yml`, port 8092). It uses image e2,
  so nothing is built. The fork's engine build there is only for Qwen4's shape, so Flash-Next runs the published
  engine 0.1.84. No fork switch is set. Its settings are strata_latest's: IQ3_XXS, 204,800 tokens of context, 2
  slots, MTP drafting, the same `STRATA_SET`, and `effort_position` end (set with `POST /config` after the first
  start).
- **strata_latest and strata-data stay as they are.** The test container never mounts strata-data. It has its own
  volume, `strata-flashnext-main-data` (10 MB). The prepared files setup made from the GGUF (the 43 GB expert pack,
  its dense half and the 1.7 GB MTP drafter) are hard links in llm-models/Qwen3.8-Flash-Next/prepared-iq3_xxs/: one
  copy on disk, mounted read-only. A listing of strata-data's files before and after the links differs only in their
  link count (1 to 2). The files setup may rewrite (the drafter's vocabulary, the tokenizer, the pack's index) are
  copies in the new volume. There is no drafter `tensors/` folder, so setup never checks or rebuilds the drafter.
- **How it is measured:** `docker/local/flashnext_measure.py`, once against each server, one on the card at a time.
  It checks six fixed answers, then measures decode alone and two at once, prompt reading at 1k to 64k tokens, what
  the conversation cache brings back, and one thinking request.
- **KV streaming, and how much RAM the card can pin here.** KV streaming keeps a slot's conversation memory in RAM and
  only the last 32,768 positions on the card. At 204,800 tokens that would free an estimated 2.4 GB per slot for
  experts (setup's 13.7 KB per token, int8; not measured). Setup never turns it on under WSL ("the NVIDIA driver
  pins only about 1 GB there", docs/DETAILS.md), and Podman's containers run inside WSL2. So it is off in both
  containers. NVIDIA's CUDA on WSL guide lists pinned memory as limited and gives no number.
  `docker/local/pin_test.py` was written to measure the number on this PC. It was never run: KV streaming needs the
  whole conversation memory pinned, WSL does not allow that, and no setting raises the limit (it sits in the
  Windows side, dxgkrnl and WDDM). KV streaming is closed here.
- **Not measured yet.** storyai was using the card when this was set up. The test moves to 0.2.47 (next section).

### Moving to 0.2.47 (branch `local-flash-next-main`, 2026-12-30)

Upstream 0.2.47 (engine 0.1.99, 1,063 commits after 0.2.35) does two of the fork's engine switches its own way.
Its `main` is merged into this branch, which already holds all the fork's 0.2.35 work and the Flash-Next test.
`local-qwen4-main` stays at 0.2.35, the way back to image e2.

- **What 0.2.47 already does, so the fork's switch goes:**
  - `STRATA_CACHE_PIN_EVICT`. Upstream (#2255) keeps only the newest pinned conversation; older pinned ones leave
    after every unpinned one. Ours let any conversation leave, oldest first. Upstream's keeps pins a little longer.
  - `STRATA_CACHE_ROOT_PAST_LEAD`. In the Qwen4 build upstream keeps the root at the end of the client's system
    prompt, after the effort turn the template writes first (S2, #12162). A system prompt now gets its checkpoint
    from its second read on, so one read once costs nothing. That was the cost that made `prompt-cache-root=1024`
    no faster on 0.2.35 (config C above), so storyaiapp's question about shorter system prompts is measured again.
- **What 0.2.47 still lacks, so the fork's change stays:**
  - `STRATA_BT_LOGPROBS`, logprobs on a batch slot's later tokens. 0.2.47 still answers logprobs with `parallel`
    only for `max_tokens` 1. Its batch loop writes a slot's tokens in four places, as 0.2.35's did. The fork's change
    is in the one-card place; the other three are the pipelined path, which runs only with more than one card.
  - The server's `strata_*` fields and their modules, the slot trace and the session wait.
- **Merge conflicts (dry run):** `conversation_cache.hpp` and its test (upstream's taken, the pin switch and its
  tests go), `generate.cpp` (the two switches go, the logprobs stay), `server.py`, `structured.py`,
  `settings-register.json`. Every other file merges cleanly.
- **Image and compose:** the published 0.2.47 CUDA 13 image by its digest as the base; `Containerfile.qwen4main`'s
  server hash and file list from the merge; the pin and root switches out of `docker-compose.qwen4main.yml`.
  0.2.47 pauses a long prompt read for the replies every 512 tokens by default in the Qwen4 build; ours was
  measured at 1,024 on 0.2.35, so both are measured again. The Flash-Next test runs on the same image.
- **Before it serves** (when the card, RAM and CPU are free): the engine build, the whole check, storyaiapp's call
  shapes (`m_mix.py` with and without `prompt-cache-root=1024`, `m_narr.py`, `m_slots.py`, `m_dstep.py` at 512 and
  1,024, `m_pinlock.py` with upstream's eviction), then a storyaiapp run.
  - Qwen4: image e2 (0.2.35) and the 0.2.47 image on the same day, in the order e2, 0.2.47, e2. If the two e2 runs
    differ, that much of any difference is noise. The e2 numbers above (2026-12-19) are from before a VM restart.
  - Flash-Next, three points: strata_latest (0.2.13), the test container on image e2 (0.2.35) before it moves to
    the new image, then 0.2.47. That shows which version brought any change.
- **The merge (2026-12-30), not built or run yet.** The six files are resolved as planned. Only the server tests that
  cover the merged parts were run (25 files in `terminal/serve`: 443 passed, 3 skipped); the whole check waits for
  the build. What the merge changed for storyaiapp:
  - `tool_choice: "none"` now keeps the tools in the prompt for every request, not only with `strata_keep_tools`
    (upstream #8649 / #7546; the engine bans the call opener). `strata_keep_tools` still works and its guard still
    runs, so storyaiapp needs no change. Whether to drop the field later is for storyaiapp to say.
  - `strata_format_position` now chooses upstream's own placement (`default_position`). Without the field, a Qwen4
    request now gets the format directive at the end of the last user message (upstream A23 #8940); on 0.2.35 it
    went in the system message. `"start"` still puts it in the system message.
  - Upstream puts every new request waiting for a slot in arrival order (or short first with
    `STRATA_ADMIT_SHORT_FIRST`); `strata_priority` background requests still go last.
  - One merge bug found and fixed by the tests: `strata_constrained` with `tool_choice: "none"` was turned off,
    because the tools are no longer removed for "none". It now holds the schema as before.
  - `docker-compose.qwen4main.yml` and `Containerfile.qwen4main` still name the two removed switches. They change
    with the 0.2.47 image; until then they describe image e2, which reads them.

### Qwen4 on 0.2.48 against image e2 (branch `local-flash-next-main`, 2026-12-31)

Upstream 0.2.48 (engine 0.1.100) is merged on top of 0.2.47 (6a3cc80a4). The test runs in its own container,
`strata_qwen4_0248` on port 8093, with its own volume `strata-qwen4-0248-data` (its own 5.2 GB dense conversion; the
model files are links into llm-models). Image e2 (`strata_qwen4_main`, 0.2.35) stays as it is, the backup that is known to
work. One container on the card at a time. All numbers: RTX 4090, WSL2 (52 GB), the same day, `docker/local/tests/`.

- **The whole check** at bcea39743: every failure is upstream's. The 72 failing Python ids and the 4 snapshot ones were
  run again on plain main (0ad1f3d24) and on ours: 71 fail on both, 1 passes alone on both (order). The host code is
  identical to main (48 failures there, no browser, no Harness). cmake, docs (7/7) and app-gate (7/7) pass. Upstream's
  `serve/test_vision_workdir.py` still hangs on both.
- **e2 twice and 0.2.48** (`run_set.sh`: m_mix, m_narr, m_slots, m_dstep). e2's two runs agree, so the differences are
  not noise.

  | | e2, run A / B | 0.2.48 as shipped | 0.2.48, `STRATA_MTP_2TIER_VOCAB=0` |
  |---|---|---|---|
  | m_mix prompt reading | 24.6 / 24.0 s | 22.3 s | 22.3 s |
  | m_mix cached | 44% | 39% | 39% |
  | 19,567-token read beside a reply, first token | 5.39, 5.09 / 5.11, 5.11 s | 4.43, 4.18 s | 4.71, 4.70 s |
  | 1 at once (round 1 / 2) | 163, 167 / 162, 170 tok/s | 135, 156 | 187, 201 |
  | 2 at once | 209, 243 / 212, 232 | 164, 179 | 231, 256 |
  | 4 at once | 279, 296 / 266, 315 | 262, 292 | 312, 342 |

  - **The slower writing comes from one default.** On this card (sm_89) 0.2.48 turns on 38 speed switches; one of them,
    `STRATA_MTP_2TIER_VOCAB` (a two-tier draft vocabulary), costs about 20% with four slots and batch drafting here.
    Off, 0.2.48 writes faster than e2 at every load. Drafting is checked against the model, so the text is the same.
  - **Fewer cached tokens:** 0.2.48 gives a new system prompt its checkpoint from its second read on (upstream S2), so
    the second call of a new prompt reads it again (m_mix turn 1, m_pinlock's unpinned second ask). Prompt reading is
    still faster in all.
- **Experts on the card: 8,710 against e2's 9,428.** 0.2.48 keeps 512 MiB free for the slots' KV to grow (#10669,
  written for Windows' driver) and prices the draft head at 244 MiB (e2: 23), so 1.36 GB stayed unused.
  `vram-reserve-mib=100` (default 700) brings 9,131 back and still leaves 760 MiB free (e2: about 850). Writing is the
  same (204 tok/s alone, 339 at four in round 2); the long reply beside the 19.6k read took 11.7 / 12.0 s against
  13.7 / 14.4 s at 700. The rest has no setting.
- **Yield 512 against 1,024:** 512 makes the 19.6k read 0.7-0.9 s slower to its first token (5.37-5.61 s against 4.70 s)
  for a slightly shorter longest pause (0.27-0.36 s against 0.34-0.38 s). 1,024 stays.
- **`prompt-cache-root`:** 0.2.48's launcher drops `--set prompt-cache-root` (the engine reads it but its `--help` does
  not list it). The engine's default is 2,048 tokens. On 0.2.35, 1,024 was no faster. Left out.
- **Pins (`m_pinlock.py`):** as e2 with its pin switch: the last 5 pinned kept (1,647 cached each), the first 3 gone.
- **Logprobs on batch slots (`STRATA_BT_LOGPROBS`, the fork's):** works; every logprob is its token's top pick
  (300 of 300, 292 of 293).
- **llguidance** (upstream's token masks; not in upstream's published image; image `0.2.48-fork-g1-llg`). `m_json.py`:
  without it 47 of 48 answers valid (one 502); with it 24 of 24, and faster once warm: 0.63 s a call alone (0.91-0.96
  without), 1.72 s at four (2.95-3.09). Plain text is not slower (344 tok/s at four). The first run after a start was
  slower (1.08 s a call). A small sample.
- **Pictures.** Upstream's GPU reader is elastic: it borrows 1,528 MiB of experts for each picture call, reloads in
  0.33-0.40 s, then gives them back; 0 MiB when idle, writing speed unchanged. Each large picture is about 1,000 image
  tokens. storyaiapp's own pictures (three characters, 1025x1535 and 2564x3840; the world spine 1672x941), with
  3840x2160 pictures for the ones never seen:

  | Narrator turn, 4 pictures | CPU reader | GPU reader | GPU, pictures in their own message |
  |---|---|---|---|
  | First turn (all 4 read) | 18.4 s | 4.4 s | |
  | The same pictures again | 1.1 s | 1.1-1.8 s | 0.9-1.0 s (9,855 tokens reused) |
  | A new 4K place picture | 5.4 s | 2.5 s | 2.0 s |
  | Picture call beside a long reply | first token 8.1 s after it was sent | 5.1 s; the reply never paused | |

  The engine knows a picture it has read (by key), so the same picture is not read again. Its prompt is reused only
  up to the last checkpoint: pictures in their own message, before the story, end on one, so the next turn reuses them.
  A map needs more detail than 1,024 tokens a picture (a 4K map is read at about 1,350x760); `--vision-tokens` raises
  that, at a longer first read. Not measured: there is no map yet.
  Pictures are not sent with every call (only when a call needs them, as storyaiapp gets built). Pinned or not, the
  same pictures came back from the cache after 70 and after 200 other conversations (9,448 of 10,248 tokens, 0.63 s;
  `m_picpin.py`): 0.2.48's disk tier for parked conversations (3.9 GB by then, up to 32 GB) brings them back. A pin
  (`strata_prefix` `{"messages": 2}` with the pictures in the second message) matters only once that tier is full.
- **Memory.** A start fills the VM's file cache (the launcher checks all 22.6 GB of model files) and the parked
  conversations grow up to 8 GB; with the VM's 52 GB limit, Windows fell under 2 GB free twice and the watchdog stopped
  the test scripts. Clearing the VM's clean cache before and after each start (`vm/drop_cache.sh`, the user's OK) keeps
  Windows at 6-15 GB free through the start and 12+ GB in the runs. The first request after it is slower once (137 tok/s).
- **`strata monitor` in the container** needs the key: 0.2.48's Docker start keeps it out of the preset. The compose
  file now gives the container `STRATA_API_KEY`, so `podman exec -it strata_qwen4_0248 strata monitor` works again.

### storyai's first run on 0.2.48: repeats, checks' reuse, the narrator's first call (2026-12-31)

storyai's run (73 calls valid, 205-230 tok/s writing) raised three questions. Read from the code and the server logs
(counts only), plus two small tests on the idle server (`m_sample.py`, `m_checkpin.py`, neutral text):

- **The narrator repeats more (8 redrafts in 32 turns on 0.2.35, 20 in 13 on 0.2.48). Not found on the server side.**
  The request's temperature, top_p and top_k win over everything, as before; presence 0.0 is "off"; no repetition,
  DRY or presence default is added; neither volume has a `sampling` block or shared Chat settings; seeds are fresh per
  request; the sampler is unchanged for 0.7 (only NaN and tiny temperatures became greedy). Drafted tokens are kept
  only when they equal a token sampled from the model, so drafting does not change the sampling. Measured: 8 sampled
  replies to one prompt were all different, none was the greedy one, and they shared 0.5 words (thinking off) and 6.4
  words (thinking low) with it from the start. The narrator's output is the same shape on both (median 3,461 against
  2,983 tokens, draft acceptance 59% against 58%), and the thinking budget ran out less often on 0.2.48 (10 in 64
  narrator calls). storyai's narrator system prompt was the same in both runs (its 6,510-token form first showed on
  e2 on 2026-12-22 19:53, 32 calls). What changed: the engine's arithmetic (0.2.48's default-on speed switches) and
  Qwen4's wrap-up text when the budget runs out (`...time to give my answer.</think>`, no line break). 13 turns is a
  small sample. The trace does not say which sampling a request ran with (an opt-in field would be a fork change).
- **Checks reuse almost nothing (1.2%).** The shape engine checkpoints the end of a system message only from its
  second read and only 2,048 tokens or more past the template's header; a message boundary only 8,192 tokens or more
  in. storyai's checks are about 2,000-2,400 tokens in all, so no checkpoint is left where their shared part ends.
  `m_checkpin.py` (6 checks a turn sharing about 2,000 tokens, `strata_format_position` "end"): 0 of 18 reused
  anything; with the shared part pinned (`strata_prefix` `{"message": 1, "chars": len(situation)}`) the other checks
  reused 94% (1,794 of 1,900) and took 0.33 s instead of 0.60 s. Pins outlived the next run's other calls. On e2 the
  checks' reuse was low as well (side 4-5%, narrator-session checks 15%, from a few calls).
- **The narrator's first call of a turn reuses 6,510.** The same on e2: 416 of 585 first-of-turn calls reused about
  6,480 (median 6,476); on 0.2.48 the median is 6,510, and calls right after a narrator call reuse more than on e2
  (median 12,676 against 11,884). The turn's prompt differs from the last one right after the system message, so the
  system message's checkpoint is all any cache can give; first calls whose prompt allowed more resumed (10,970,
  13,878). Not an eviction and not streaming.
- **Also seen.** 0.2.48's launcher adds `--prompt-cache-spread` (keep checkpoints spread back from one conversation's
  end) where e2 dropped the least recently used. Its rule assumes one growing conversation sorted by length; the solo
  path's 6 checkpoints mix storyai's prompts in the order they were saved. Unconfirmed static analysis: no A/B yet
  (`"prompt_cache_spread": false` in the config turns it off). The RAM cache holds 8 GB, about 19 narrator-sized
  conversations (64 places); 208 were pushed out of RAM in the run, 31 went to the disk tier, none were read back.

**storyai's answers, and the server's side of them (2026-12-31, later).** On 30-odd turns the repeats held: 67
redrafts for repeating in 43 turns on 0.2.48 (2 turns failed) against 8 in 32 on 0.2.35, with the same script and
narrator code. Their refused drafts copy whole sentences (median 3). Thinking that hit the budget is not the cause
(refused 71% against 67%). Read and measured here:

- **Two more server changes checked, neither is the cause.** Qwen4's card sampling is the same in both versions, and
  both servers' configs name the same family (`qwen4exp_q4_lite`). 0.2.48 no longer raises presence_penalty to 1.5
  for Qwen4 when it catches the thinking looping (#9197; temperature is still raised to 1.0), but that rescue fired
  0 times in either server's whole log. Since the last start the server noted only routine things: 54 thinking
  wrap-ups, 10 "thinking limited", 2 replies cut while thinking; no draft downgrade and no loop rescue.
- **storyai's 98 narrator calls matched to the trace** (`vm/narr_calls.sh` and `narr_match.py`; the log keeps no
  reply ids, so by completion tokens within 15 minutes): all 89 calls with a token count matched, 0-18 s apart. Every
  narrator call resumed from a checkpoint (at least the 6,510-token system message). Refused for repeating: 68% of the
  calls that resumed 7,000 or more, 65% of those that resumed only the system message. Refused and accepted drafts
  had the same draft acceptance (55-57%) and first-token time; refused ones had longer prompts (median 13,627 against
  10,372): later turns' prompts are longer (a redraft resends the turn's messages with a few hundred characters of
  notes at the end, storyai's correction). Nothing in the trace tells a refused draft from a kept one.
- **One pin or several (storyai's issue 075).** The live state keeps one pinned prefix: a new pin replaces the old.
  Each parked conversation keeps its own pinned checkpoint; when room is needed the unpinned leave first, then the
  older pinned ones, and only the newest pinned conversation is protected (upstream #2255; the fork's
  `STRATA_CACHE_PIN_EVICT` went with 0.2.47). `m_checkpin.py` modes `own` and `storypins`, storyai's layout (a
  two-sentence system message, the situation as its own message, `{"messages": 2}`): the other checks reused 94%
  (1,900 of 2,015, 0.26 s) alone, and 94% (1,901 of 2,016, 0.30 s) with two other conversations pinning their own
  6,500- and 3,000-token system messages between the checks of each turn. Those two kept their pins as well (only
  their first reads reused nothing). So the checks and the story calls can both pin.
- **Still open: the repeats.** What is left is the engine itself (0.2.35's against 0.2.48's) or the narrator's inputs
  (its state block is built from checks, which now run with llguidance on). The way to
  tell them apart is the same narrator requests on both servers: storyai keeps one run's narrator requests on its
  own side, sends each a few times to 0.2.48 and to e2 (a container swap, the user's OK), and scores them with its own
  repetition check. More repeats from e2 on the same requests, or none, says which side it is.
  storyai's set: 10 narrator requests from one 8-turn run of the same script (the first drafts of turns 2-8 and 3
  redrafts), each sent 4 times as captured (streamed, 0.7 / 0.8 / 20, presence 0, effort low, budget 4,096,
  `strata_prefix {"messages": 3-5}`, no seed), scored by its own check (runs of 12 words shared with the last 5
  passages). The 0.2.48 half ran first; the e2 window is about 70 minutes (the 40 replays, then 4 live runs of 8 turns).
- **The replay's answer (storyai, 2026-12-31): not the engine.** The same 10 requests, 4 replies each, its own check
  with no repair: 0.2.48 refused 18 of 40 for repeating (mean 2.35 copied sentences), e2 20 of 40 (5.03). It depends
  on the request far more than on the server (one request 4 of 4 on 0.2.48, another 4 of 4 on e2); all 80 finished
  normally. Live runs with today's app: e2 1.24 repetition redrafts a turn (29 turns), 0.2.48 1.57 (30 turns), e2
  on 22 December 0.25. Both servers repeat about five times as often as then, so the change is on storyai's side.
  Its lead: a one-line comment edit to its profile on 31 December changed the profile's hash, its stage cache keys
  on that hash, so every run since plays a newly staged world (the narrator's system message grew from 6,476 to
  6,510 tokens, as the trace showed). storyai tests it by restoring the old hash. Nothing more is needed here;
  0.2.48 serves again.
- **Closed (storyai, 2026-12-31): the cause was its test, not the server.** Its test jumps 13 days ahead with no
  minds running; in the newly staged world the story's lead stayed unconscious every turn, so each turn the user
  waited with nothing new and the narrator filled its length by repeating itself. With the old staging restored on
  0.2.48: 0.43 repetition redrafts a turn against 0.25 on 22 December. storyai now logs each narrator call's
  response id, so a later match against the trace can go by id and time.
- **Decision (the user, 2026-12-31): storyai stays on 0.2.48.** `strata_qwen4_0248` (image
  `strata-qwen4-main:0.2.48-fork-g1-llg`, `docker-compose.qwen4-0248.yml`) is storyai's server at 10.89.5.1:8091.
  e2 (`strata_qwen4_main`, 0.2.35) stays stopped as the way back; old images and e2's volume are kept until the user
  says otherwise.

### Abliterated Balanced files for a later test (2026-12-31)

The user asked about an abliterated Qwen4 (lower refusals) for storyai. Strata's catalog has abliterated GGUF builds
(SC117's GSQ-RCO IQ3_XXS and IQ2_S, Abiray's Q4_K_S, AtomicChat's), but each also changes the quantization.
`SC117/Qwen4-35B-A3B-abliterated-Strata` (Apache-2.0, revision a3abc45b) has abliterated copies of Strata's own
`.strata` builds, the same size to the byte; its PLE, MTP, Vision and Loop files have the same SHA-256 as Strata's.

- **Both Qwen4 servers run Balanced v2,** not v3: the finish marks in e2's and 0.2.48's volumes record
  8f2ee55f... (Strata's v2 Balanced, 22,636,199,936 bytes). Strata's v3 (retrained, 2026-12-10, 24,869,666,816 bytes)
  was never installed here.
- **Downloaded into `llm-models/Qwen4-35B-A3B/`** under SC117's names, the official files untouched (the user chose
  both): `Qwen4-35B-A3B-Balanced-abliterated.strata` (v2 base, 22,636,199,936 bytes, SHA-256 36d6f969...) and
  `Qwen4-35B-A3B-Balanced-v3-abliterated.strata` (v3 base, 24,869,666,816 bytes, 27e89dc8...), both checked against
  the repo's SHA256SUMS.txt. 21-36 MB/s on one connection (`dl_hf_direct.py`), the VM's file cache flat while it ran.
- **The maker's numbers (its model card, not ours):** Balanced-v3 against official v3, a top-4096 approximation:
  KLD 0.0347, the same top token 93.0%, perplexity +0.48%; refusals 3 of 40 with thinking off, 1 of 40 on high. It was
  checked on the q4-lite engine (0.1.79), which upstream removed in 0.2.34; nobody has run it on the main engine.
- **Next, in a swap window after the repeat comparison:** a container and volume of its own
  (strata_qwen4_abl / strata-qwen4-abl-data) from the 0.2.48 image with today's settings; its Balanced link points at
  the v2-based file first (only the abliteration differs), so its first start converts the dense half from that file.
  To check then: Strata knows Balanced by size, so it must not call the file broken because its SHA-256 differs (no
  official finish mark is copied in). The draft head was trained on the original weights; acceptance may drop a little.

### Later, each only if the numbers ask for it

- **Strata's official Balanced v3 against v2 (the user, 2026-12-31: to test at some point).** Both Qwen4 servers run
  v2 (22.64 GB); v3 (24.87 GB, retrained, the code marks it "QAT", 2026-12-10) was never installed. The repo has no
  measured quality comparison of v3 against v2. Web summaries credit v3 with 6x faster prompt reading, but that was
  the main engine against strata-q4-lite on a small card that spilled: since 0.2.34 every tier, v2 or v3, runs on
  the main engine (`qwen4_family.main_route_default`), and v2 here already writes 204 tok/s and reads a 19,600-token
  prompt to its first token in 4.7 s. On the 4090 v3 leaves more experts in RAM than v2's 1,109 of 10,240. The test:
  download the official v3 into `llm-models` (24.87 GB; not there yet), a container of its own, storyai compares the
  writing, and the speed is measured beside v2. With SC117's two abliterated files (above) that makes four builds to
  compare: v2, v3, and each abliterated.
- Setting a conversation aside on Qwen4 (problem 4): phase 6.
- Tools together with a structured answer (problem 11).
- A clear answer instead of a 502 when a structured answer reaches its cap (problem 10). First check what 0.2.28
  does.
- The model's text in a structured answer's 502, opt-in: **built (2026-12-05), `terminal/serve/error_text.py`.** The
  server checks the answer before anything records it, so a 502 keeps no text. In the replay of storyaiapp's 14
  perception calls (2026-12-05, thinking off, temperature 0.2, 5 sends each), 5 failed every time with "Expecting
  value: line 1 column 1". Sent without `response_format`, 4 of them were refusals and 1 was story prose instead of
  JSON. The client could not tell a refusal from a format error.
  - A request on `/v1/chat/completions` with `"strata_error_text": true` gets the failed answer in the 502's error
    object as `model_text`, and its reasoning as `model_reasoning` when it had any. They are never in `message`,
    which storyaiapp quotes back to the model in its retry. Streamed, the error object at the end of the stream
    carries them the same way. A value that is not true or false is a 400.
  - The text goes only to the client that asked. It is not printed, and the monitor's record of the request keeps the
    error without it (storyaiapp's rule D52: logs carry counts and identifiers only).
  - Checked by `terminal/serve/test_error_text.py`: without the field the 502 is as before; with it, both ways; the
    monitor's records hold the error but not the text; false and a good answer change nothing.
  - Not taken by `/v1/responses` or `/v1/messages`.
- MTP drafting with several requests at once on Qwen4 (problem 8): built on branch `q4-batch-mtp` and measured, in
  "Drafting beside other requests on Qwen4" above.
- Warming the expert cache after a start (problem 12).
- `BYIELD` in Qwen4's engine: a long prompt read gives way at a chunk boundary to a waiting request, as the Strata
  engine's does (problem 7). Then a foreground request would not wait for a background read already under way.
- The effort sentence moved on Qwen4 (problem 2), only if phase 1 does not solve it, and only with quality
  measured, since Qwen4's template is meant to be exact.

Problems 9 and 13 are watched, not built for. Phase 0 tells whether Qwen4 has them.

## Keeping up with upstream

- `main` stays an exact copy of upstream (GitHub's "Sync fork").
- `local-qwen4-35b` is the local setup. Each phase is its own branch from it, merged back when it passes its
  tests and its measurement.
- After each upstream sync: merge `main` into the setup branch, then into the open phase branch; run upstream's
  tests (`python -m pytest tests/terminal`, the server tests in `terminal/serve`) and ours; rebuild.
- A feature worth sharing goes upstream as an issue first, then a pull request (`[Engine]` or `[Other]` in the
  title, per `CONTRIBUTING.md`). Whatever upstream takes, we no longer carry.
- **The image's base and its engine are fixed (2026-12-08).** Upstream published the `0.2.28-cuda13` tag again on
  2026-12-07 (engine 0.1.76; `serve/server.py`, `qwen4_kind.py`, `replicas.py` and 12 files of the Control changed).
  Image p20 was built on it, and at its start the launch fetched the published engine 0.1.77; the cleanup after an
  update keeps the two newest packages by version and removed the fork's pinned 0.1.75.2-local, so p20 ran the
  published engine without the prefix cache (its start line has no "prefix cache on"). The engine log of p19's 36
  hours before it shows no error. Since p21: `docker/local/Containerfile.qwen4` builds on the first 0.2.28 image
  (`localhost/strata-qwen4:0.2.28`) and stops when the base's `server.py` is another; `docker-compose.qwen4.yml` sets
  `STRATA_UPDATE_FEED` to a folder that does not exist, so a start reads no feed and runs the pinned engine. The
  cleanup's disregard of the pin is upstream's (`strata_control/shape_engine.py`, `_prune`), not reported yet.
- **The sync to 0.2.29 (2026-12-08), on branch `sync-0.2.29`.** Two merges of `main`: v0.2.29 (364 commits since the
  fork's base), then the 62 Intel Arc commits after it (Control 0.1.78; engine version 0.1.78, Qwen4's CUDA engine
  unchanged by them). Four conflicts, all in Qwen4's engine (`q4_attn.cu/.hpp`, `q4_mixers_fn.cu`, `q4_serve.hpp`),
  each side kept. Upstream's new paths and how they meet the fork's:
  - Its NVIDIA paths for RTX 50 cards (`STRATA_NV_Q4` / `STRATA_BW_Q4`, `q4_bw.hpp`) are compiled in only with
    `-DQ4LITE_BW_Q4=ON`; the fork's build leaves it off. That keeps out their fifth KV pool (an elastic `ix_pooled`),
    which the prefix cache does not copy. Off, every card runs the stock path.
  - Its device-side pick (`dev_pick`) and the Strix Halo radix arena run only in halo mode. A request with logprobs
    never takes `dev_pick`, and neither DFlash2 nor MTP drafts for it.
  - Image p22 builds on `ghcr.io/niko1221/strata:0.2.29-cuda13` named by its digest. Its 212 Python files are
    v0.2.29's; of the files the fork copies, only `server.py` differs from them beyond the fork's changes, by five
    lines that run on Intel (sycl) only. The fork's engine is 0.1.78-local, built for sm_89.
  - p22's first start fetched Qwen's new draft layer (2026-12-07), `Qwen4-35B-A3B-MTP.strata`, 375 MB, as the
    0.2.29 release says: 0.2.29's catalog has its checksum, and the engine starts with it. The rest of the start
    matches p21's: 17,362 of 18,640 MiB of experts on the card (p21: 17,376), mixers state 580.8 MiB for 3 slots.
  - Checked on the card (p22, RTX 4090, 2026-12-08), each once:
    - Prefix cache: a 4,726-token prompt resumed at 4,608 tokens in another slot.
    - Logprobs: all checks pass. One check still expected `max_tokens` 8 with logprobs to be a 400 (phase 3); since
      `strata_value_probs` it is a 200 with an entry per token (the engine writes a batch slot's later tokens'
      logprobs), and the check now asks for that: 7 entries for 8 tokens, the eighth the end of the turn.
    - `strata_thinking`, `strata_error_text`, sessions and priority: as on p20/p21.
    - Phase 8/9: requests alone take the single-request path; a request left alone goes back to it (`back=1`).
    - `strata_keep_tools` on Q4O's mind and two follow-ups: 22,528 tokens reused, 0 replaced, 2.6 and 3.3 s against
      9.4 and 10.0 s as captured.
    - `strata_constrained` and `strata_value_probs` on a made-up decision: the same replacement at the same logprob.
    - Decode steps (recreated with 4, then back to 1): 23–24 tok/s during a marked read, against 8 unmarked (phase 7:
      23).
  - Speed, one run each on p22: a request alone 252 tok/s (185 and 196 on 0.2.28, same test and prompt), three at once
    60–62 each (as before). Most likely the new draft layer; not measured apart from the engine.
  - Answers at temperature 0 match p20's (the published 0.2.28 engine) byte for byte, except a reply whose thinking
    a budget of 64 cut. Its answer differs from p20's but reads right, and is the same alone (single path, MTP) and
    beside another request (batch slot): the difference is the engine build's, not a path of the fork's.
  - storyaiapp's Q6J on p22 (2026-12-08 12:17-12:34 PST, against Q6I on p21): all 10 turns, no 502; median turn
    97.5 s (86.8) with about 40% more work; reuse as before; chapters 179 tok/s (163), notes update 200 (186), narrator
    158 (157). Their verdict: keep p22. The 23 keep calls replaced nothing (`fixed=0`); 42 constrained calls had a fix.
  - **The drafter's counts (p23).** storyai asked for the drafter's acceptance by kind of call. In an engine with
    several slots, upstream's single-request path (`q4_serve_batch.hpp`, since `--parallel` came) drafts with MTP but
    gives the decoder no statistics and writes `0 0` for the drafts in its DONE line. So Qwen4 with slots never
    reported drafts: every record of Q6J says 0 of 0, and those minutes cannot be told apart. The fork's engine now
    counts them as the single-slot loop does (host counters, no GPU wait, the same tokens), and the trace line ends with
    `drafts=accepted/offered`. Image p23, checked on the card: temperature-0 answers and speed as p22's. Drafts accepted
    on neutral prompts: 74 and 77% (a short plan), 98% (the speed test's 300 tokens: very predictable text, hence its
    252 tok/s), 0/0 in batch slots.
  - The whole check (`tools/check`'s steps, 2026-12-08). The Python steps ran in a `python:3.12-slim` container with
    the tree mounted read-only (on Windows py-tests runs out of its hour). py-tests 17 failed of 6,154, py-serve 3 of
    2,911, py-tools 2 of 2,678. 18 of them fail the same way on an export of upstream main; the other 2 passed on
    both trees the second time (timing). With git, curl, procps and pciutils installed, 3 are left, the same on both
    trees (running as root). host-typecheck, host-test (2,598 passed) and host-build passed in a `node:24` container on
    a clone of the branch (the host needs Node 24.12 or later). snapshot 80 passed, docs 7 of 7, app-gate 7 of 7.
    cmake-cpu in a Debian container: all 494 targets built, 208 tests, none failed. py-optional did not run (it needs
    torch), and the fork has not changed its folders.
  - `local-qwen4-35b` was fast-forwarded to the branch on 2026-12-08 after the whole check and storyaiapp's verdict on
    p22. The way back is p21 (`localhost/strata-qwen4:0.2.28-fork-p21`, commit 74b6c738c).
  - The whole check again on 2026-12-11, at 3e6b135e6 (batch drafting, its compose defaults and the phase 9
    diagnosis). The same containers, now run side by side in shards (12 minutes in all). py-tests 1 failed of 6,163,
    py-serve none of 2,913, py-tools 2 of 2,697. snapshot 80 passed, host-test 2,598 passed with host-typecheck and
    host-build, cmake-cpu 494 targets and 208 tests with none failed. docs 7 of 7 and app-gate 7 of 7 on Windows.
    py-optional did not run (torch). Two of the failures (`kv_streaming_wanted` for Unsloth budget models, and the
    bench's redaction of names) fail the same way on upstream main (2026-12-08). The third, a SYCL test, expects the
    folder above the checkout to be the one mounted at `/work`. The script had cloned into `/work` itself. With the
    clone elsewhere it passed. The fork does not change `terminal/tools`.
  - `sync-0.2.29` was fast-forwarded to `q4-batch-mtp` (3e6b135e6) on 2026-12-11 after that check. Local, not pushed.
- If this becomes its own project for others: its own name with credit to Strata (MIT), a stated scope (NVIDIA,
  Linux and WSL, Docker), and upstream's update feed switched off or pointed at our own builds.

## Settled

- **storyaiapp** (2026-12-05): a new profile for Qwen4, and the code it needs from this plan (first `strata_session`),
  kept uncommitted there so it can be taken out whole. Nothing is ever committed in storyaiapp. The shipped
  profile's requests stay exactly as recorded (`tests/requests_snapshot.json`).
- **Live tests on Flash-Next** (2026-12-05): in a separate container on 0.2.28 with its own data volume, mounting
  `llm-models` read-only; `strata-data` is never touched. `llm-models` was checked the same day, read-only: it holds
  model files only (Flash-Next IQ3_XXS with Strata's `.done` markers, Qwen3.8-27B and its picture reader, the acestep
  models with Hugging Face's cache locks, an empty `templates` folder), 106 GB.
- **The fork's server in the Qwen4 container** (2026-12-05): `docker/local/Containerfile.qwen4` copies the changed
  server files onto the published image (`localhost/strata-qwen4:0.2.28-fork`); the image's 49 server files were
  checked to be this tree's (line endings aside) first. `localhost/strata-qwen4:0.2.28` is the way back.
- **Reach it from WSL, not from Windows' `127.0.0.1`** (2026-12-05): through Podman's port forwarding on Windows,
  an answer that is not streamed never arrives (the status line does, the body does not); streamed ones do. From
  WSL, `http://10.89.4.1:8090/v1` (the container network's gateway) answers both. storyaiapp uses that.

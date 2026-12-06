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
   `[checks] way = "structured"` until phase 3, so no call is refused. This is the only change to storyaiapp
   (your rule: a new profile, no code). It is chosen with the environment, no file of storyaiapp's edited:
   `STORYAI_PROFILE` (the profile folder), `STORYAI_MODEL_URL` (port 8090), `STORYAI_MODEL_NAME` (must equal the
   profile's `model`, or the profile is refused) and `STORYAI_MODEL_KEY`.
3. Run R-027's replay (turns 60 to 69 of the board's play) on Qwen4 and record, per call: time to the first
   word, cached tokens (`usage.prompt_tokens_details.cached_tokens`), time waiting for a slot, failures; and per
   turn: the turn's time and slips. These are the numbers every later phase is compared with.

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
- **Reservation:** a slot that holds a session is not given to a request of another session while any other slot
  is free. A reservation ends after an idle time (a server setting), or when every other slot is busy (the one
  used longest ago goes first). At least one slot always stays open to anyone.
- **The session's slot is busy** (its own earlier request still running): wait for it up to a short limit, then
  take another free slot. The answer is the same either way; only the cache is lost.
- **`strata_slot`** (a number): go to that slot, waiting for it. Outside `0` to `slots - 1`: a 400.
- **No field:** `pick_slot` exactly as upstream.
- **Seen in `/slots` and `/metrics`:** each slot's session and when it was last used.
- **Where it hooks in:** `pick_slot` and its callers in `terminal/serve/server.py` (five places, including the
  path that reads several waiting prompts together). The session table goes in a new module.
- **Tests:** beside upstream's slot tests (`terminal/serve/test_slot_alloc.py`), with a fake engine. One test
  shows that with the setting off and no field the choices are exactly upstream's.
- **Measured:** phase 0's replay again. Expected: the cold reads of problem 1 gone, and on Qwen4 the cached
  tokens per call far higher.

### Phase 2: Qwen4's engine built from source

Needed before any engine change (phases 3 and 4).

- Add a Qwen4 stage to `tools/docker/Dockerfile.src`, following upstream's release script
  (`SHAPE=q4_lite tools/packaging/build_cuda_linux.sh`): the `strata` program at the `q4_lite` geometry, the
  `strata-q4-lite` program from `engine/src/q4lite`, packaged with `tools/packaging/package_engine.py`. Built for
  the RTX 4090 only (`89`) to keep the build short.
- Check that Strata accepts a locally built, unsigned Qwen4 engine (it already accepts the source build's other
  shape engines), and that nothing replaces it from upstream's update feed.
- **Measured:** the same replay on our build and on the published 0.1.75.1 engine, the same day. They should
  match before anything is changed.

### Phase 3: `logprobs` on Qwen4

Answers problem 6.

- **Engine:** Qwen4's engine writes the top-K probabilities of each token, in the same line format the Strata
  engine uses, when a request asks for them. One-token requests first (all storyaiapp needs); every slot.
- **Server:** passes the request's `logprobs` to Qwen4's engine when the engine says it can, and stops refusing.
- **Checked:** the top token and its probability match the GGUF build's (`strata` program) on the same prompts.
- **storyaiapp:** the body check goes back to `probabilities`. **Measured:** R-014's labelled set (22 of 23 slips
  caught on Flash-Next).

### Phase 4: checkpoints on Qwen4

Answers problems 3 and 5 on Qwen4, with no change to storyaiapp.

- **Turn checkpoints, automatic:** like the Strata engine, Qwen4's engine saves each slot's state at the last
  message boundary (`<|im_start|>`) of every prompt: the length of the attention cache (cut back later at no cost)
  and a copy of the recurrent layers' state (about 108 MiB a slot, by Strata's own slot formula). A later request in
  that slot that agrees up to that boundary starts there instead of from 0. The server's slot choice already assumes
  this (`_slot_prefix`), so it becomes right for Qwen4 too, and storyaiapp's mind, kept notes and graph calls reuse
  the story they share. The engine already saves and restores the recurrent state for MTP's rollback, so the parts
  exist.
- **`pin=N`, explicit:** the same save at token N, for a request that carries `strata_prefix`; `ckpt=0` skips the
  save (`strata_checkpoint: false`). With sessions, every session keeps its own pin.
- **Server:** sends `pin=` and `ckpt=0` to Qwen4's engine when the engine says it takes them, and counts a
  turn-boundary match for Qwen4 again (undoing phase 1a's restriction).
- **Measured:** the replay; cached tokens per call when the 20-turn window slides.

### Phase 5: priority

Answers problem 7.

- **`strata_priority`**: `"foreground"` (the user is waiting) or `"background"`. Waiting requests are admitted
  foreground first, then in arrival order. A background request is never held back forever: after a set wait it
  counts as foreground. It hooks into the server's admission order (`_admit_next`, which already lets short prompts
  go first when asked).
- **Measured:** R-011's three entrances, and R-020's three minds on two slots.

### Later, each only if the numbers ask for it

- Setting a conversation aside on Qwen4 (problem 4).
- Tools together with a structured answer (problem 11).
- A clear answer instead of a 502 when a structured answer reaches its cap (problem 10). First check what 0.2.28
  does.
- MTP drafting with several requests at once on Qwen4 (problem 8). Hard.
- Warming the expert cache after a start (problem 12).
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

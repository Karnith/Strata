# Local test scripts (not upstream)

The fork's own measurements for the story engine and the Flash-Next test. They used to live in a session scratchpad,
which is wiped whenever the WSL VM crashes or restarts. They were recovered from the session transcript on
2026-12-30 and live here now. Every script uses neutral text and prints counts, times and short fixed answers only. A
script reads the API key from the `.env` file it is given and never prints it.

## Requests to a server (run from WSL Ubuntu)

    python3 -I docker/local/tests/m_slots.py http://10.89.5.1:8091 /mnt/d/Strata/.env TAG

| Script | What it measures |
|---|---|
| `m_mix.py` | storyaiapp's call shapes, one call at a time over several turns: cached tokens and prompt reading per kind |
| `m_narr.py` | The narrator's calls within one turn (draft, reserve draft, retry, repair, another last message), with and without a pin |
| `m_slots.py` | 1 to 4 requests at once, 500 tokens each: tok/s in all and each, first token |
| `m_dstep.py` | How long a streamed reply pauses while a fresh 16k-token prompt is read beside it |
| `m_pinlock.py` | Many pinned conversations against the conversation cache's places |
| `m_cache.py` | One long shared system brief and different short questions: serial, then three at once |
| `m_vp.py` | `strata_value_probs` in batch slots beside a long plain request |
| `m_json.py` | Structured answers in storyai's shapes (a check and a perception call with a JSON schema): 12 one at a time, 3 rounds of 4 at once, temperature 0.7. Valid answers, 502s and speed; for upstream's token masks (llguidance) against the check after the turn: `python3 -I m_json.py BASE ENV TAG` |
| `m_pics.py` | Pictures in storyai's narrator shape (written 2026-12-31; storyai has not built pictures yet): 3 character and 1 place picture at the start of the user message for 5 turns (a new place picture at turn 3), the same turns without pictures, and a picture call beside a long streamed reply. Neutral pictures made in the script. Needs the server's picture reader on: `python3 -I m_pics.py BASE ENV TAG [SIZE]` |
| `m_bench.py` | Logprobs with batch slots: one request, then two together, at temperature 0, with and without logprobs. Writes the JSON `m_lpcheck.py` reads. Written again on 2026-12-31 after the first one was lost: `python3 -I m_bench.py BASE ENV TAG OUT.json` |
| `m_lpcheck.py` | Checks a temperature-0 run's logprobs (every token its row's top pick) from `m_bench.py`'s JSON: `python3 -I m_lpcheck.py OUT.json` |

`start_traced.sh TAG COMMAND...` starts a container with both memory recorders running: `vm/mem_trace.sh` (the VM) and `host_mem_trace.ps1` (Windows: free RAM, committed memory, the WSL VM's working set; the VM's file cache counts as used there). Both write to `docker/local/logs/` and print a summary. `model_guard.sh TAG [VM_MIN_MB] [WIN_MIN_MB]` is the RAM watchdog for model runs only (not for builds or the whole check): start it after the engine has started and memory settled; below 3 GB available in the VM or 2 GB free on Windows it stops the test scripts (the `m_*.py` runs in WSL Ubuntu), never the server. It ends when `docker/local/logs/guard-TAG.stop` appears; log in `docker/local/logs/guard-TAG.txt`. Before every container start `vm/drop_cache.sh` clears the VM's clean file cache (the user's OK, 2026-12-31): the VM's 52 GB limit and Windows' own ~14 GB do not both fit in 64 GB, so stale cache plus a Strata start left Windows 1-4 GB free. `run_set.sh PORT TAG [SCRIPTS]` (in WSL Ubuntu) runs storyaiapp's call shapes one after another into `docker/local/logs/TAG-<date>.txt`; it reaches each container through its own Compose network's gateway (e2 10.89.5.1, strata_qwen4_0248 10.89.6.1; 127.0.0.1 does not work). `m_pics.py ... [SIZE]` takes `WxH` (e.g. `3840x2160`, as storyai may send) and `M_PICS_FILES=GLOB[:GLOB]` for real pictures read in place (storyai's own: never copied into the repo, only counts, sizes and times printed). `find_pics.sh DIR` and `pic_dims.py FILE...` list picture folders and dimensions from headers only. `m_picpin.py ... [CHURN]` (with `M_PICS_FILES`): pinned against unpinned pictures sent again after CHURN other conversations. `m_sample.py ... [N]`: is a sampled request really sampled (storyai's narrator sampling N times against greedy, thinking off and low; a neutral prompt). `m_checkpin.py ... [TURNS]`: checks that share a system message and situation, without and with the shared part pinned (`M_CHECKPIN_MODES=pinned` for one mode); modes `own` and `storypins` use storyai's check layout (the situation as its own message, `{"messages": 2}`), `storypins` with two other conversations pinning their own long system messages inside each turn. `narr_match.py CALLS IDS.md [HOURS_TO_UTC]`: storyai's table of narrator reply ids and outcomes matched to `vm/narr_calls.sh`'s calls (the log keeps no reply ids; by completion tokens), refused against kept drafts. `dl_hf_direct.py DEST_DIR REPO REVISION NAME:SIZE:SHA256...` downloads model files from Hugging Face without filling the VM's file cache (2 GiB ranges, each retried; every 256 MiB synced and dropped from the cache; a file keeps its `.part` name until size and SHA-256 match). Run it in a short-lived helper container with `llm-models` mounted writable and the Strata image's own Python (`/opt/strata/terminal/python/bin/python3.12`; the image has no curl).

`../flashnext_measure.py` is the Flash-Next comparison (speed, answers, prompt reading, thinking).

## Reading the VM (`vm/`)

    MSYS_NO_PATHCONV=1 wsl -d podman-machine-default -u root -- sh /mnt/d/Strata/docker/local/tests/vm/m_cc.sh

These only read logs and volume files, except `fn_link.sh` and `fn_vol.sh`. Those made the Flash-Next test's hard
links and volume once (2026-12-19), and each stops if its work is already there.

| Script | What it does |
|---|---|
| `m_cc.sh` | strata_qwen4_main's conversation cache since the engine's start: parks, refusals, evictions, pinned ones that left |
| `m_start.sh` | strata_qwen4_main's engine start: the INFO switches, batch drafting, the engine path (check `-local`) |
| `m_run2.sh` | A storyaiapp run's trace lines after the last test request: reuse, drafts, slot waits |
| `m_persist.sh` | Which `--set` values strata_qwen4_main's volume preset keeps |
| `m_ready.sh` | Waits until strata_qwen4_main answers a request |
| `fn_base.sh` | Lists strata-data's prepared Flash-Next files (sizes, times, inodes, links) and the run config's hash. Compare with `strata-data-baseline-2026-12-19.txt`: only the five big files' link count (2) and the disk's device number may differ |
| `mem_trace.sh` | Records the VM's memory every second through an engine start (`sh mem_trace.sh TAG [MAX_S]`, then start the container): the lowest free RAM and when, the biggest process then, when and where it settled, swap. Per-second log in `docker/local/logs/mem-TAG.txt` |
| `mem_settle.sh` | Waits until the VM's available memory settles (three readings 10 s apart within 200 MB) before a model loads. Run it before every start of a Strata container |
| `mem_cache.sh`, `done_marks.sh` | The VM's available memory, file cache and dirty pages on one line; the SHA-256 each model file's finish mark (`.done`) records in a volume, so which build a server really runs (2026-12-31: both Qwen4 servers run Balanced v2) |
| `q4_vol.sh` | Lists image e2's volume (strata-qwen4-main-data): sizes, inodes, link counts |
| `q4_0247_vol.sh` | Made the 0.2.47 test volume (strata-qwen4-0247-data) once on 2026-12-31: symlinks to llm-models and e2's small files copied; stops if the volume is not empty |
| `fn_peek.sh`, `fn_link.sh`, `fn_vol.sh` | How the Flash-Next test's links and volume were made |
| `server_notes.sh`, `server_notes_last.sh`, `note_count.sh`, `log_tail.sh`, `log_since.sh`, `last_activity.sh` | A volume's server log (`VOL=<volume>`): the kinds of `[strata]` notes with numbers folded (whole log, or since the last start), counts of given notes, the newest notes without progress lines, and when the last request finished (to see that nobody is using the server) |
| `trace_shape.sh`, `check_reuse.sh`, `narr_out.sh`, `narr_first.sh`, `narr_calls.sh`, `run_rates.sh`, `reuse_when.sh` | The slot trace lines (`STRATA_SLOT_TRACE=1`): which fields they carry; constrained calls' reuse per session; narrator calls' output, prompt and draft acceptance; first-of-turn narrator calls against the rest; every narrator call with thinking, one line each (done time, prompt, reused, out, drafts); thinking-budget wrap-ups per engine start; when a given reuse value first and last showed (2026-12-31, storyai's questions on 0.2.48) |
| `eng_shapes.sh`, `eng_cache_lines.sh` | The engine log: line kinds matching a pattern, and the conversation cache's size and park / restore / evict counts per engine start |
| `find_cfg.sh`, `cfg_diff.sh`, `cfg_key.sh`, `launch_args.sh` | A volume's run configs and settings files (which carry sampling keys), the masked difference of one file between two volumes, one key's values in a volume's run configs (`K=arch`; key-like names refused), and the engine arguments a launch actually used |

## The whole check in containers (`check/`)

    docker/local/tests/check/run_all.sh COMMIT

Runs tools/check's Python, snapshot, host and CPU CMake steps in Linux containers, sharded, on a clone at COMMIT; the
logs go to `C:/Users/Tyr/strata-check-out`. docs and app-gate run on Windows (`python tools/check --only docs,app-gate`).
`cuda_compile.sh` is the cuda-compile step for sm_89 in the CUDA 13 build image. All of them use the card, RAM and CPU
heavily: only when nothing else needs them.

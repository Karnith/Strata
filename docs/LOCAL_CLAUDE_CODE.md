# Local Claude Code profile for this PC

Prepared October 8, 2026 for the RTX 4090 (24 GiB), i9-13900KF, about 64 GiB installed RAM,
and Podman WSL2 initially exposing about 49 GiB. The running container is Strata 0.1.41 with
Qwen3.8-Flash-Next GSQ-RCO IQ3_XXS. This is a proposed quality-oriented starting point,
not an experimentally established optimum. The user applied the server profile using
PowerShell. Verification confirmed the backup, the configured 16,384-token thinking cap,
sampling and recovery settings, and a loaded, idle API with 131,072-token capacity.

After those benchmarks, the user raised WSL's configured memory cap to 56 GB and
restarted Podman. The VM now exposes about 54.9 GiB of Linux RAM, versus about 49 GiB
during the original benchmarks. The saved server configuration, prepared complete
profile and Compose context are now 204,800 tokens. The
[200K context test](../bench/local-context-200k-tests/README.md) compares a fresh
128K baseline against this larger capacity on the same 54.9 GiB VM. The pre-change
server configuration is `/data/config/strata-iq3_xxs.json.before-200k.bak`.

## Where the configuration lives

`/data/config/strata-iq3_xxs.json` is inside the container. `/data` is the Podman volume
`strata-data`; the Linux VM stores that volume under
`/var/lib/containers/storage/volumes/strata-data/_data`.
It is not a directory on the Windows D: drive.

The configuration before applying the profile was copied to `D:\Strata\strata-iq3_xxs.json`.
A proposed configuration is `D:\Strata\strata-iq3_xxs.claude-code.json`.
Both contain the API key and are already excluded from Git and Docker image builds.
Editing either local copy does not change the volume automatically.

To refresh the current local copy:

```powershell
podman cp strata:/data/config/strata-iq3_xxs.json D:\Strata\strata-iq3_xxs.json
```

The web app at `http://127.0.0.1:8089` also exposes the thinking budget, sampling and
Anthropic thinking policy in About -> Model settings. Changes there apply on restart.

## Proposed server settings

The prepared profile preserves the engine arguments, model paths, authentication and
network settings. Its additions are:

```json
{
  "fit_max_tokens": true,
  "reasoning_budget_tokens": 16384,
  "anthropic_thinking": "on_request",
  "reasoning_close_retry": true,
  "tool_call_recovery": true,
  "sampling": {
    "temperature": 1.0,
    "top_p": 0.95,
    "top_k": 20,
    "min_p": 0.0
  }
}
```

This is a fragment; do not replace the complete existing file with it.
The prepared complete file already merges these settings.

- The 16,384-token hard thinking cap leaves about 16K answer tokens under a 32,768-token
  request output limit, minus wrap-up overhead. At the measured generation rate near
  100 tok/s, consuming the full thinking budget alone could take roughly 2.7 minutes.
  For routine tasks, an 8,192-token hard cap is a less costly starting point.
- High effort is requested by the launcher. Effort and the hard thinking cap are separate.
  Anthropic `thinking.budget_tokens` only selects a level in Strata; the Strata config's
  `reasoning_budget_tokens` supplies the hard cap. Requests can override it.
- `on_request` lets short Claude helper calls that do not ask for thinking answer directly.
- `reasoning_close_retry` allows one continuation for an empty reply ending inside its
  thinking. It does not create extra room after a request exhausts its output limit.
- `tool_call_recovery` accepts documented alternate tool-call forms. This is a parser
  compatibility option, not a change to model weights or an intelligence improvement.
- Sampling follows [Qwen's published thinking-mode settings](https://huggingface.co/Qwen/Qwen3.8-Flash-Next#best-practices).
  Requests that explicitly supply sampling fields override these defaults. Its quality
  and throughput on this particular PC have not been measured; earlier speed tests used
  temperature zero. Presence/repetition penalties remain at their neutral defaults.

The current profile uses 204,800 context, INT8 KV, automatic expert cache/prefill,
resident experts and MTP/speculation depth 4. Leave effort placement at its
trained position (`start`), and keep the default prompt-prefix cache. No additional
multi-conversation RAM cache or concurrent inference slots are enabled in this profile.

To apply the prepared complete file, first finish any active inference request, then:

Use PowerShell for these Windows commands. Git Bash rewrites Linux container paths;
if using Git Bash, prefix path-bearing Podman commands with `MSYS_NO_PATHCONV=1`
and use a Windows-style local path such as `D:/Strata/strata-iq3_xxs.claude-code.json`.

```powershell
podman exec strata /opt/strata/.venv/bin/python -c "import shutil; shutil.copy2('/data/config/strata-iq3_xxs.json', '/data/config/strata-iq3_xxs.json.before-claude-profile.bak')"
podman cp D:\Strata\strata-iq3_xxs.claude-code.json strata:/data/config/strata-iq3_xxs.json
podman restart strata
```

To restore the settings before the thinking/sampling profile (also 128K context):

```powershell
podman exec strata /opt/strata/.venv/bin/python -c "import shutil; shutil.copy2('/data/config/strata-iq3_xxs.json.before-claude-profile.bak', '/data/config/strata-iq3_xxs.json')"
podman restart strata
```

To retain the thinking/sampling profile but return only the context to its pre-200K
configuration:

```powershell
podman exec strata /opt/strata/.venv/bin/python -c "import shutil; shutil.copy2('/data/config/strata-iq3_xxs.json.before-200k.bak', '/data/config/strata-iq3_xxs.json')"
podman restart strata
```

For either 128K rollback, change Compose's `CONTEXT` back to `"131072"` and use the
earlier `"100000"` Claude auto-compact window instead of the current `"180000"`.
Update the prepared full profile too before applying it again.

## Claude Code and compaction

Claude Code was updated by the user from 2.0.62 to 2.1.295. The launcher dry-run
verified version 2.1.295. After the server capacity change, the launcher and settings
example use a 180,000-token auto-compact window with a 90% threshold, a 32,768-token
output limit, and high effort. The earlier user settings selected `opus[1m]`; the
launcher overrides that selection for its session because Strata's actual capacity
is 204,800 tokens. The saved global Claude settings have not been edited by this work.

The launcher pins the request model to `claude-sonnet-4-5` without `[1m]`, requests high
effort and thinking, and limits output to 32,768. Its compatibility path for the earlier
2.0.62 CLI uses a 50% compaction threshold. That installed threshold calculation was approximately
`(200000 - 32768) * 0.5 = 83616` input tokens. Runtime tool overhead can affect the actual
boundary; use `/context` and confirm auto-compaction is enabled in `/config`.
All pinned model families route to the same local model. Calling it a Claude model in
the request does not make Strata run Claude or change Qwen's weights.

On CLI versions 2.1.223 or later, the launcher uses a 180,000-token auto-compact window
and 90% threshold instead, following the current documented gateway controls.
Compaction settings are conservative headroom choices, not measured quality optima.
The window is intentionally smaller than the server capacity to leave room for output
and tool overhead. If you already merged the earlier settings example, update
`env.CLAUDE_CODE_AUTO_COMPACT_WINDOW` from `"100000"` to `"180000"` and restart Claude.
The user performed the CLI update. No saved Claude settings were changed by the launcher
or its dry-run verification, and no interactive Claude session was started by that check.

Run from the repository you want the coding assistant to work on:

```powershell
& D:\Strata\tools\start_claude_strata.ps1
```

Preview the routing and limits without starting a session or displaying the key:

```powershell
& D:\Strata\tools\start_claude_strata.ps1 -DryRun
```

The launcher reads the Strata workspace's `.env` key (or `STRATA_API_KEY` already in the
environment), sets process variables for the child session, and restores their earlier
values after it exits. It does not edit Claude's saved user settings. Configure the
server's hard thinking budget separately; `-ThinkingTokens` only sets the client field.

See [Claude Code model and compaction configuration](https://code.claude.com/docs/en/model-config#context-window-and-auto-compaction)
and [environment variables](https://code.claude.com/docs/en/env-vars).

## Use settings.json instead of the launcher

The equivalent modern-client settings are in
[`claude-strata.settings.example.json`](../claude-strata.settings.example.json).
Merge its keys into `%USERPROFILE%\.claude\settings.json` to make Strata the default
for your Windows Claude Code sessions. Replace existing `model` and `effortLevel`
values, merge the `env` object, and preserve permissions, hooks and unrelated settings.
Replace the token placeholder with the `STRATA_API_KEY` value from `D:\Strata\.env`;
this is Strata's key, not a Hugging Face key. JSON does not automatically read that
`.env` file. Restart Claude Code, run `claude` normally, and use `/status` to confirm
the settings source and model and `/autocompact` to inspect the window override.
The Claude-named model is only the client protocol identifier; Strata still runs Qwen.

For one project instead of every session, merge the same keys into that project's
`.claude/settings.local.json` and keep the credential-bearing file out of Git.
For a one-launch profile, fill in a private copy of the example and run
`claude --settings <path-to-private-copy>` from your working repository.
The prepared server configuration must still be applied independently to enforce its
hard thinking cap. The example has only a placeholder and contains no real credential.

## Long sessions and limits of the evidence

The [local benchmark](../bench/local-context-tests/README.md) measured about 102-107 tok/s
generation across fresh 16K-112K real-source prompts, and one 32,218-token response.
It did not test unattended multi-hour sessions. Both long-code attempts with thinking
disabled failed the task; no general coding-quality optimum was established.

Keep auto-compaction on. Maintain decisions, constraints, changed files, test results
and the next actions in a short project file that the model can reread after compaction.
Keep Claude's project instructions concise. Read relevant files and use tests and diffs
to verify each change. Start a new task session when changing objectives, carrying over
that project state. A context cache speeds matching prefixes; it does not preserve facts
that a client omits or loses in a summary. No configuration guarantees indefinite quality.

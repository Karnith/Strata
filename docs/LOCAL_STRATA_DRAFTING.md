# Switching the drafter between DFlash2 and MTP in the strata_latest container

Observed November 12, 2026, on the `strata_latest` container from `docker-compose.yml`
(RTX 4090, Qwen3.8-Flash-Next IQ3_XXS from `/models`, 200K context, built from source at
commit `13eedf55`).

A drafter guesses the next few words, and the model checks all the guesses at once. Correct
guesses make answers faster. Strata has two drafters for this model:

- **DFlash2**: a separate small drafter (incoai/Qwen3.8-Flash-Next-DFlash2, Apache-2.0).
  Strata downloads it once (1.21 GB) and packs it into `/data/Strata-data/dflash2/`.
- **MTP**: the model's own draft layer.

With `drafting` left on Auto, this build picks DFlash2 on this card. `strata launch --plan`
shows `drafting  DFlash2`. Strata's own table lists the RTX 40 series as not tested with
DFlash2. On this PC it ran fine.

**DFlash2 answers one request at a time.** The start log says so:
`DFlash2 answers one request at a time, so Strata set this model to one request at a time.`
If several apps or agents send requests at once, they wait in turn. MTP can answer several at
once.

## When to switch to MTP

- Requests queue up and you need several answered at once.
- Answers get slower, the start fails or the server stops, and the log points at DFlash2.

## Where the setting lives

The container has no environment variable for the drafter. The setting is the `drafting`
field of the saved launch preset, on the `strata-data` volume:

```
/data/config/strata/launch-presets/docker.json
```

| Value | Meaning |
| --- | --- |
| `null` | Auto. On this PC today that means DFlash2. A newer Strata may choose differently. |
| `"mtp"` | Always MTP. |
| `"dflash2"` | Always DFlash2, even if a newer Strata's Auto picks MTP. |
| `"off"` | No drafter. Slower; saves about 1 GB of graphics memory. |

At every start the container loads this preset, puts the compose settings on top and saves
it again. Compose never sets `drafting`, so the value you choose stays through restarts and
`podman compose up -d --build`. It is lost only if the `strata-data` volume is deleted or
`PRESET` is changed.

## Check the current setting

Git Bash (`MSYS_NO_PATHCONV=1` stops Git Bash from turning the Linux paths into Windows
paths):

```sh
MSYS_NO_PATHCONV=1 podman exec strata_latest grep '"drafting"' /data/config/strata/launch-presets/docker.json
```

PowerShell:

```powershell
podman exec strata_latest grep '"drafting"' /data/config/strata/launch-presets/docker.json
```

To see which drafter the next start will use, without changing anything:

```sh
MSYS_NO_PATHCONV=1 podman exec strata_latest strata launch --plan --preset docker
```

Look at the `drafting` line.

## Switch to MTP

The container must be running. Git Bash:

```sh
MSYS_NO_PATHCONV=1 podman exec -w /opt/strata/terminal strata_latest /opt/strata/terminal/python/bin/python3 -c "from strata_cli.launch import store; s = store.load('docker'); s.drafting = 'mtp'; store.save(s, 'docker')"
podman restart -t 120 strata_latest
```

PowerShell:

```powershell
podman exec -w /opt/strata/terminal strata_latest /opt/strata/terminal/python/bin/python3 -c "from strata_cli.launch import store; s = store.load('docker'); s.drafting = 'mtp'; store.save(s, 'docker')"
podman restart -t 120 strata_latest
```

This uses Strata's own preset code, so the file stays valid. The change takes effect at the
restart, and the model loads again, which takes a few minutes. On November 12 the plan for
MTP showed `Nothing to download`.

The DFlash2 files in `/data/Strata-data/dflash2/` (about 0.86 GB) are then unused. Keep them
if you may switch back; otherwise Strata downloads the drafter again.

## Switch back to DFlash2

Use the same commands with another value:

- `s.drafting = None`: back to Auto (DFlash2 on this PC today).
- `s.drafting = 'dflash2'`: DFlash2 even if a newer Strata's Auto chooses MTP.

Then run `podman restart -t 120 strata_latest`.

## Confirm after the restart

```sh
podman logs --since 15m strata_latest 2>&1 | grep -i -E "dflash2|drafting|one request at a time"
```

`--since 15m` keeps the lines of earlier starts out: a restart keeps the same container, and
its log keeps growing. With DFlash2 the log shows `The DFlash2 drafter is ready.` and the
one-request-at-a-time line. With MTP neither line appears in that start.

The flag behind all of this is `strata launch --drafting auto|mtp|dflash2|off`
([TERMINAL_LAUNCH.md](TERMINAL_LAUNCH.md)). The Auto rules are in
`strata_control/drafting.py` (`choice_of`).

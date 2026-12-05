# Enable images in the existing Strata container

The image-upload error means the running server has no configured vision encoder.
The model supports images, but the server needs the separate 0.9 GB mmproj file and
the `strata-vision` executable. The repository Dockerfile builds that executable by
default (`BUILD_VISION=1`). This has not been checked inside the currently busy
container, and vision has not been enabled or tested there by this work.

The prepared Compose setting is `VISION: cpu`. CPU vision keeps the encoder weights
out of VRAM to preserve room for the expert cache. It adds image-encoding latency
and RAM use. GPU vision is faster but consumes about 1.4 GB of VRAM in the published
benchmarks, leaving fewer experts cached. Neither mode's performance has been
measured on this PC. The main engine also needs its image-processing path enabled.

## Apply when the container is available

These PowerShell commands download the encoder, back up and update the saved config,
then restart the container. Finish the other project's work before running them.

```powershell
podman cp D:\Strata\tools\configure_container_vision.py strata:/tmp/configure_container_vision.py
podman exec strata /opt/strata/.venv/bin/python /tmp/configure_container_vision.py --mode cpu --max-tokens 1024 --threads 8
podman restart strata
```

The helper uses the current config inside `strata-data`, preserving its context, KV,
model paths, API key, sampling, thinking and other server settings. It adds only the
vision section and `--vision` engine argument. It uses the container's setup downloader
and model-family URL to fetch the encoder into `/data/models/`. It does not download
the language-model shards, rerun full setup, start another engine or restart the server.
If configuration changes while downloading, it refuses to overwrite them.

For a preview, add `--dry-run` to the helper command. Do not add `REINSTALL=1` when
using this method. Environment variables alone do not rewrite an existing saved config.

At restart, wait for the ready message, reload the web UI and attach a small test image.
In Claude Code, retry the image after the server is ready. If the helper reports that
`strata-vision` is missing, rebuild the image with `BUILD_VISION=1` before proceeding;
do that during maintenance, since recreating the container interrupts the other project.

## Image detail and rollback

The prepared CPU profile allows up to 1,024 image tokens, versus setup's CPU default
of 300. More image tokens retain more detail for screenshots, small text and charts,
but take longer to encode. This is a maximum; a small image can use fewer tokens.
It is not a guarantee that the model reads every label correctly.

Before writing, the helper creates a timestamped backup inside `/data/config/` and
prints its path. To roll back, copy that backup onto `/data/config/strata-iq3_xxs.json`
inside the container and restart. Change Compose's `VISION` to `no` too if you want
future setup passes to retain text-only operation. Backups contain the API key.

References: [Strata vision settings and measurements](https://github.com/Niko1221/Strata/blob/main/docs/DETAILS.md#images-vision)
and [container configuration](https://github.com/Niko1221/Strata/blob/main/docs/INSTALL.md).

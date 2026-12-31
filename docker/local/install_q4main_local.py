"""LOCAL ADDITION (not upstream). Install the fork's `strata` for Qwen4-35B-A3B (docker/local/build-q4main.sh: the main
engine at the q4_lite geometry) as a local q4_lite engine package beside the published one, and choose it
(docs/STORY_ENGINE_PLAN.md, "Qwen4 on the main engine"). Run by docker/local/Containerfile.qwen4main with the image's
own Python:

    python3 install_q4main_local.py <new strata> <BUILD-q4main.json> <components folder>

The new package is the published package's files with `strata` replaced: strata-vision and the CUDA libraries are the
published ones, copied. Its BUILD.json names the fork's build, and its manifest lists every file's SHA-256 and says
"local": true and no signature, as `strata components add-build` writes for the Strata engine
(terminal/strata_control/local_engine.py). Strata never picks a local package by itself: the shape's pin
(<shape root>/.updates/state.json, engine.pinned, which `strata components use` writes) chooses it. The published
package stays, so removing the pin is the way back inside the image.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

from strata_control import engine_component as ec, shape_engine

SHAPE = "q4_lite"
PROGRAM = "strata"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def main(program: Path, build_record: Path, components: Path) -> None:
    root = shape_engine.root(SHAPE, components)
    published = [item for item in shape_engine.installed(SHAPE, components) if not item.local]
    if not published:
        sys.exit(f"no published {SHAPE} engine package under {root}")
    base = published[-1]
    build = json.loads(build_record.read_text(encoding="utf-8"))
    archs = [f"sm_{a}" for a in str(build["arch"]).replace(",", ";").split(";") if a.strip()]
    stage = ec.engine_dir(root) / ".fork-stage"       # (a dot folder: scan() skips it)
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)
    raw = dict(base.raw)
    for entry in raw["files"]:
        rel = entry["path"]
        dst = stage / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        if rel != "BUILD.json":
            shutil.copy2(program if rel == PROGRAM else base.root / rel, dst)
        if rel == PROGRAM:
            dst.chmod(0o755)
    # in its package folder the program finds the CUDA libraries beside it ($ORIGIN): every one must be there
    missing = [line.strip() for line in subprocess.run(["ldd", str(stage / PROGRAM)], capture_output=True, text=True).stdout.splitlines() if "not found" in line]
    if missing:
        sys.exit(f"{PROGRAM} needs libraries the package lacks: {missing}")
    said = subprocess.run([str(stage / PROGRAM), "--version"], capture_output=True, text=True, check=True).stdout.splitlines()[0]
    version = said.split()[-1]
    if said != f"{PROGRAM} {version}":
        sys.exit(f"{program} --version says {said!r}")
    published_build = json.loads((base.root / "BUILD.json").read_text(encoding="utf-8"))
    # since 0.2.47 the Control reads these to keep KQP and parallel slots on: the fork's program must be built as the published one
    for key in ("verify_max_t", "kv_stream_chunk_guard", "kqp_fix"):
        if key in published_build and build.get(key) != published_build[key]:
            sys.exit(f"{key}: the fork's build has {build.get(key)!r}, the published package {published_build[key]!r}")
    (stage / "BUILD.json").write_text(json.dumps({**published_build, **{k: build[k] for k in ("verify_max_t", "kv_stream_chunk_guard", "kqp_fix") if k in build},
                                                  "version": version, "source": "docker/local/build-q4main.sh",
                                                  "archs": str(build["arch"]), "cuda": build.get("cuda"), "fork": True}) + "\n",
                                      encoding="utf-8")
    entries = [{"path": e["path"], "sha256": sha256(stage / e["path"]), "bytes": (stage / e["path"]).stat().st_size}
               for e in raw["files"]]
    name = f"{version}-{base.platform}-{base.backend}-{base.variant}-local" if base.variant else f"{version}-{base.platform}-{base.backend}-local"
    target = ec.engine_dir(root) / name
    if target.exists():
        shutil.rmtree(target)
    stage.rename(target)
    raw.update(version=version, archs=archs + [f"compute_{archs[-1][3:]}"], files=entries, signature=None, local=True,
               build_id=f"local:docker/local/build-q4main.sh cuda {build.get('cuda')}",
               notes=f"the story-engine fork's {PROGRAM} for {SHAPE} (built from source); the other files are {base.version}'s")
    (target / ec.MANIFEST).write_text(json.dumps(raw, indent=1) + "\n", encoding="utf-8")
    ec.verify(ec.read_manifest(target, shape_engine.component_id(SHAPE)), full=True)
    state = root / ec.UPDATE_STATE
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text(json.dumps({"schema_version": 1, "engine": {"pinned": name}}, indent=1) + "\n", encoding="utf-8")
    chosen = shape_engine.find(SHAPE, components, backend="cuda", full=True)
    if chosen.root.name != name:
        sys.exit(f"Strata chooses {chosen.root.name}, not {name}")
    print(f"{PROGRAM} {version} ({', '.join(archs)}) for {SHAPE} installed as {name} and chosen; {base.root.name} kept")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]))

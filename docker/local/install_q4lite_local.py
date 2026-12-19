"""LOCAL ADDITION (not upstream). Install the fork's strata-q4-lite (docker/local/build-q4lite.sh) as a local Qwen4
engine package beside the published one, and choose it (docs/STORY_ENGINE_PLAN.md, phase 2). Run by
docker/local/Containerfile.qwen4 with the image's own Python:

    python3 install_q4lite_local.py <new strata-q4-lite> <BUILD-q4lite.json> <components folder>

The new package is the published package's files with strata-q4-lite replaced: the other programs (`strata` at the
q4_lite geometry, strata-vision) and the CUDA libraries are the published ones, copied. Its manifest lists every
file's SHA-256 and says "local": true and no signature, as `strata components add-build` writes for the Strata engine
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
PROGRAM = "strata-q4-lite"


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
        sys.exit(f"no published {PROGRAM} package under {root}")
    base = published[-1]
    build = json.loads(build_record.read_text(encoding="utf-8"))
    archs = [f"sm_{a}" for a in str(build["arch"]).replace(",", ";").split(";") if a.strip()]
    stage = ec.engine_dir(root) / ".fork-stage"       # (a dot folder: scan() skips it)
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)
    raw = dict(base.raw)
    entries = []
    for entry in raw["files"]:
        rel = entry["path"]
        src = program if rel == PROGRAM else base.root / rel
        dst = stage / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        if rel == PROGRAM:
            dst.chmod(0o755)
        entries.append({"path": rel, "sha256": sha256(dst), "bytes": dst.stat().st_size})
    # in its package folder the program finds the CUDA libraries beside it ($ORIGIN): every one must be there
    missing = [line.strip() for line in subprocess.run(["ldd", str(stage / PROGRAM)], capture_output=True, text=True).stdout.splitlines() if "not found" in line]
    if missing:
        sys.exit(f"{PROGRAM} needs libraries the package lacks: {missing}")
    said = subprocess.run([str(stage / PROGRAM), "--version"], capture_output=True, text=True, check=True).stdout.splitlines()[0]
    version = said.split()[-1]
    if said != f"{PROGRAM} {version}":
        sys.exit(f"{program} --version says {said!r}")
    name = f"{version}-{base.platform}-{base.backend}-{base.variant}-local" if base.variant else f"{version}-{base.platform}-{base.backend}-local"
    target = ec.engine_dir(root) / name
    if target.exists():
        shutil.rmtree(target)
    stage.rename(target)
    raw.update(version=version, archs=archs + [f"compute_{archs[-1][3:]}"], files=entries, signature=None, local=True,
               build_id=f"local:docker/local/build-q4lite.sh cuda {build.get('cuda')}",
               notes=f"the story-engine fork's {PROGRAM} (built from source); the other files are {base.version}'s")
    (target / ec.MANIFEST).write_text(json.dumps(raw, indent=1) + "\n", encoding="utf-8")
    ec.verify(ec.read_manifest(target, shape_engine.component_id(SHAPE)), full=True)
    state = root / ec.UPDATE_STATE
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text(json.dumps({"schema_version": 1, "engine": {"pinned": name}}, indent=1) + "\n", encoding="utf-8")
    chosen = shape_engine.find(SHAPE, components, backend="cuda", full=True)
    if chosen.root.name != name:
        sys.exit(f"Strata chooses {chosen.root.name}, not {name}")
    print(f"{PROGRAM} {version} ({', '.join(archs)}) installed as {name} and chosen; {base.root.name} kept")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]))

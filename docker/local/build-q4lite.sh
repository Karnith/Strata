#!/bin/sh
# LOCAL ADDITION (not upstream). Build the story-engine fork's Qwen4 engine, strata-q4-lite, from engine/src/q4lite
# (docs/STORY_ENGINE_PLAN.md, phase 2), with the configure arguments tools/packaging/build_cuda_linux.sh uses for the
# released package (SHAPE=q4_lite), but only for the cards named in ARCH (default 89, the RTX 4090).
#
#   docker/local/build-q4lite.sh            # from Git Bash, in the repository
#   ARCH="86;89" JOBS=8 docker/local/build-q4lite.sh
#
# Runs in localhost/strata-q4build:cuda13.0 (docker/local/Containerfile.q4build). engine/ is mounted read-only; the
# build folder lives in the volume strata-q4lite-build, so the next run compiles only what changed. The program lands
# in build-q4lite-fork/strata-q4-lite (build*/ is ignored by git), where docker/local/Containerfile.qwen4 takes it.
# CLEAN=1 empties the build folder first.
set -eu
repo=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd -P)
win=$(cd "$repo" && (pwd -W 2>/dev/null || pwd))          # Git Bash: D:/Strata, which podman on Windows mounts
arch=${ARCH:-89}
jobs=${JOBS:-12}
image=${Q4BUILD_IMAGE:-localhost/strata-q4build:cuda13.0}
mkdir -p "$repo/build-q4lite-fork"
MSYS_NO_PATHCONV=1 podman run --rm \
    -v "$win/engine:/src/engine:ro" -v strata-q4lite-build:/build -v "$win/build-q4lite-fork:/out" \
    -e ARCH="$arch" -e JOBS="$jobs" -e CLEAN="${CLEAN:-0}" "$image" sh -euc '
  [ "$CLEAN" = 1 ] && rm -rf /build/q4lite
  cmake -G Ninja -S /src/engine/src/q4lite -B /build/q4lite -DCMAKE_BUILD_TYPE=Release "-DQ4LITE_CUDA_ARCH=$ARCH" \
      -DQ4LITE_VENDORED_ZSTD=ON -DCMAKE_CXX_FLAGS=-DSTRATA_GGUF_MAIN_DISABLED=1 \
      -DCMAKE_BUILD_WITH_INSTALL_RPATH=ON -DCMAKE_SKIP_BUILD_RPATH=OFF "-DCMAKE_INSTALL_RPATH=\$ORIGIN" >/build/configure.log
  tail -3 /build/configure.log
  started=$(date +%s)
  cmake --build /build/q4lite --target strata-q4-lite -j "$JOBS"
  echo "compiled in $(( $(date +%s) - started )) s"
  cp /build/q4lite/strata-q4-lite /out/strata-q4-lite
  /out/strata-q4-lite --version | head -1
  printf "{\"arch\": \"%s\", \"cuda\": \"%s\"}\n" "$ARCH" "$(nvcc --version | sed -n "s/.*release \([0-9.]*\),.*/\1/p")" > /out/BUILD-q4lite.json
  ls -l /out/strata-q4-lite; sha256sum /out/strata-q4-lite
' 2>&1 | grep -v "^$\|^==\|NVIDIA\|nvidia\|Copyright\|license\|License\|Use the NVIDIA\|docs.nvidia\|GPU functionality\|CUDA Version"

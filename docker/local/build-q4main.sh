#!/bin/sh
# LOCAL ADDITION (not upstream). Build the main `strata` engine for Qwen4-35B-A3B (the q4_lite shape) from this tree, with the
# configure arguments tools/packaging/build_cuda_linux.sh uses for the released package (VARIANT=cuda13, SHAPE=q4_lite),
# but only for the cards named in ARCH (default 89, the RTX 4090). 0.2.35 runs every Qwen4 tier on this program
# (docs/STORY_ENGINE_PLAN.md, "Qwen4 on the main engine"); the fork's engine changes for it are opt-in.
#
#   docker/local/build-q4main.sh            # from Git Bash, in the repository
#   ARCH="86;89" JOBS=8 docker/local/build-q4main.sh
#
# Runs in localhost/strata-q4build:cuda13.0 (docker/local/Containerfile.q4build). engine/ and tools/ (the HY4 programs'
# sources, which the engine's CMake names) are mounted read-only; the build
# folder lives in the volume strata-q4main-build, so the next run compiles only what changed. The program lands in
# build-q4main-fork/strata (build*/ is ignored by git). CLEAN=1 empties the build folder first.
set -eu
(set -o pipefail 2>/dev/null) && set -o pipefail   # (a failed build is not hidden by the filter at the end)
repo=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd -P)
win=$(cd "$repo" && (pwd -W 2>/dev/null || pwd))          # Git Bash: D:/Strata, which podman on Windows mounts
arch=${ARCH:-89}
jobs=${JOBS:-12}
image=${Q4BUILD_IMAGE:-localhost/strata-q4build:cuda13.0}
mkdir -p "$repo/build-q4main-fork"
MSYS_NO_PATHCONV=1 podman run --rm \
    -v "$win/engine:/src/engine:ro" -v "$win/tools:/src/tools:ro" -v strata-q4main-build:/build -v "$win/build-q4main-fork:/out" \
    -e ARCH="$arch" -e JOBS="$jobs" -e CLEAN="${CLEAN:-0}" "$image" sh -euc '
  [ "$CLEAN" = 1 ] && rm -rf /build/q4main
  real=""; for a in $(echo "$ARCH" | tr ";," "  "); do real="$real;${a}-real"; done; real=${real#;}
  last=$(echo "$ARCH" | tr ";," "  " | awk "{print \$NF}")
  cmake -G Ninja -S /src/engine -B /build/q4main -DCMAKE_BUILD_TYPE=Release -DSTRATA_ENABLE_CUDA=ON -DSTRATA_BUILD_TESTS=OFF \
      -DSTRATA_EXPERIMENTAL_SM60=OFF -DSTRATA_NATIVE_EXPERTS=ON -DSTRATA_PORTABLE=ON -DSTRATA_Q6K_EXPERTS=ON \
      -DSTRATA_BUILD_HY4_FLASH=ON "-DCMAKE_CUDA_ARCHITECTURES=${real};${last}-virtual" -DSTRATA_GEOMETRY=q4_lite \
      -DCMAKE_BUILD_WITH_INSTALL_RPATH=ON -DCMAKE_SKIP_BUILD_RPATH=OFF "-DCMAKE_INSTALL_RPATH=\$ORIGIN" >/build/configure.log
  tail -3 /build/configure.log
  started=$(date +%s)
  cmake --build /build/q4main --target strata -j "$JOBS"
  echo "compiled in $(( $(date +%s) - started )) s"
  cp /build/q4main/strata /out/strata
  /out/strata --geometry | head -1
  /out/strata --version 2>&1 | head -1
  printf "{\"arch\": \"%s\", \"cuda\": \"%s\", \"shape\": \"q4_lite\"}\n" "$ARCH" "$(nvcc --version | sed -n "s/.*release \([0-9.]*\),.*/\1/p")" > /out/BUILD-q4main.json
  ls -l /out/strata; sha256sum /out/strata
' 2>&1 | grep -v "^$\|^==\|NVIDIA\|nvidia\|Copyright\|license\|License\|Use the NVIDIA\|docs.nvidia\|GPU functionality\|CUDA Version"

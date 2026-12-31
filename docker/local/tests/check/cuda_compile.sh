#!/bin/sh
# tools/check's cuda-compile step (the Flash-Next `strata`, the preset's release flags, compile and link only) in the
# CUDA 13 build image, for sm_89 only (as STRATA_CHECK_CUDA_ARCHS=89-real would). engine/ and tools/ read-only.
set -eu
MSYS_NO_PATHCONV=1 podman run --rm -v D:/Strata/engine:/src/engine:ro -v D:/Strata/tools:/src/tools:ro \
  -v strata-q4main-build:/build localhost/strata-q4build:cuda13.0 sh -euc '
  cd /src/engine
  cmake --preset cuda-compile -B /build/cc -DCMAKE_CUDA_ARCHITECTURES=89-real > /build/cc-configure.log 2>&1 || { tail -20 /build/cc-configure.log; exit 1; }
  started=$(date +%s)
  cmake --build /build/cc --target strata -j 12 > /build/cc-build.log 2>&1 || { grep -n "error" /build/cc-build.log | head -20; exit 1; }
  echo "cuda-compile passed in $(( $(date +%s) - started )) s"
  /build/cc/strata --version | head -1; /build/cc/strata --geometry | head -1
  grep -c "warning" /build/cc-build.log || true
  grep -n "generate.cpp:\(194[7-9][0-9]\|2014[0-9]\|2192[0-9]\|2788[0-9]\|2789[0-9]\|2790[0-9]\|3133[0-9]\)" /build/cc-build.log | head || true
'

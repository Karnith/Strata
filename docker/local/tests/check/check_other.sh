#!/bin/sh
# The non-Python steps of tools/check on a clone at COMMIT.   check_other.sh host|cmake COMMIT
set -u
what=$1; commit=$2
if [ "$what" = cmake ]; then
  apt-get update -qq >/dev/null 2>&1; apt-get install -y -qq cmake ninja-build g++ git >/dev/null 2>&1
fi
git config --global --add safe.directory '*'
git clone -q --no-hardlinks /src /work && cd /work && git checkout -q "$commit" || { echo "$what: clone failed"; exit 2; }
echo "$what at $(git log -1 --format='%h %s' | cut -c1-70)"
if [ "$what" = host ]; then
  node --version
  python3 tools/check --only host-typecheck,host-test,host-build > /out/host.log 2>&1; rc=$?
  tail -12 /out/host.log
  for f in $(ls -d /tmp/strata-check-*/ 2>/dev/null); do for s in host-test host-typecheck host-build; do
    [ -f "$f/$s.log" ] && { cp "$f/$s.log" /out/; grep -nE "^not ok|error TS|Error:" "$f/$s.log" | head -20; }; done; done
  echo "host rc=$rc"
else
  cmake --version | head -1; g++ --version | head -1
  cd /work/engine
  cmake --preset cpu-check -B /build > /out/cmake-cfg.log 2>&1; rc=$?; echo "configure rc=$rc"; [ $rc -eq 0 ] || { tail -20 /out/cmake-cfg.log; exit $rc; }
  cmake --build /build --parallel 8 > /out/cmake-build.log 2>&1; rc=$?; grep -E "error|FAILED" /out/cmake-build.log | head -20; tail -1 /out/cmake-build.log; echo "build rc=$rc"
  [ $rc -eq 0 ] || exit $rc
  cd / && ctest --test-dir /build --output-on-failure --parallel 8 --timeout 120 --no-tests=error > /out/ctest.log 2>&1; rc=$?
  grep -E "tests passed|tests failed|\(Failed\)|\(Timeout\)" /out/ctest.log | head -30; echo "ctest rc=$rc"
fi

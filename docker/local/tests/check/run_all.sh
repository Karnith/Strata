#!/bin/bash
# The whole check (tools/check's steps) at COMMIT in Linux containers, sharded.  Run from Git Bash:
#   docker/local/tests/check/run_all.sh COMMIT [OUT]
# The step scripts are read from this folder; the logs go to OUT (default C:/Users/Tyr/strata-check-out, outside the repo,
# so a crash of the WSL VM does not take them). docs and app-gate run on Windows (python tools/check --only docs,app-gate).
commit=$1
C=$(cd "$(dirname "$0")" && pwd -W)
O=$(cygpath -m "${2:-$HOME/strata-check-out}")
mkdir -p "$O"
export MSYS_NO_PATHCONV=1
PY=docker.io/library/python:3.12-slim
NODE=docker.io/library/node:24-bookworm
# ONLY="pytests2 pyserve0 ..." runs just those (e.g. the shards a stop cut short); empty: all of them.
run() {   # image name script args...
  local img=$1 name=$2; shift 2
  if [ -n "${ONLY:-}" ]; then case " $ONLY " in *" $name "*) ;; *) return 0;; esac; fi
  timeout 5400 podman run --rm --name "chk-$name" -v d:/Strata:/src:ro -v "$C:/chk:ro" -v "$O:/out" "$img" \
    sh -c "sed 's/\r\$//' /chk/$1 > /tmp/s.sh && sh /tmp/s.sh $2 $3 $4 $5" > "$O/run-$name.txt" 2>&1
  echo "[$(date +%H:%M:%S)] $name done: $(tail -1 "$O/run-$name.txt")"
}
echo "[$(date +%H:%M:%S)] start at $commit"
for k in 0 1 2 3 4; do run $PY "pytests$k" check_py.sh py-tests $k 5 $commit & done
for k in 0 1; do run $PY "pyserve$k" check_py.sh py-serve $k 2 $commit & done
run $PY pytools check_py.sh py-tools 0 1 $commit &
for k in 0 1 2; do run $NODE "snapshot$k" check_py.sh snapshot $k 3 $commit & done
run $NODE host check_other.sh host $commit &
run $PY cmake check_other.sh cmake $commit &
wait
echo "[$(date +%H:%M:%S)] all done"

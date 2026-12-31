#!/bin/bash
# Starts a container with both memory recorders running (2026-12-31): vm/mem_trace.sh (the VM) and host_mem_trace.ps1 (Windows).
#   docker/local/tests/start_traced.sh TAG COMMAND...     e.g. ... start_traced.sh q4-0248-first podman start strata_qwen4_0248
# 5 s of readings before COMMAND, then it waits until the VM recorder sees memory settle (or 30 minutes), and prints both summaries.
tag=${1:?TAG}; shift
here=$(cd "$(dirname "$0")" && pwd)
MSYS_NO_PATHCONV=1 wsl -d podman-machine-default -u root -- sh /mnt/d/Strata/docker/local/tests/vm/mem_trace.sh "$tag" 1800 > /dev/null &
v=$!
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$(cygpath -w "$here/host_mem_trace.ps1")" -Tag "$tag" -MaxS 1800 > /dev/null &
h=$!
sleep 5
echo "[$(date +%H:%M:%S)] $*"
"$@"
wait $v $h
tail -1 "$here/../logs/mem-$tag.txt"; tail -1 "$here/../logs/host-mem-$tag.txt"

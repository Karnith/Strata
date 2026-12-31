#!/bin/bash
# RAM watchdog for model runs only (2026-12-31, the user: "only when containers are actually running to use the models").
# Start it AFTER the engine has started and memory settled (an engine start dips under 1 GB free on its own; that is
# recorded by start_traced.sh, never stopped). Run from Git Bash:   docker/local/tests/model_guard.sh TAG [VM_MIN_MB] [WIN_MIN_MB]
# Every 5 s: the VM's available memory (vm/mem_now.sh, read-only) and Windows' free memory. Below VM_MIN_MB (default 3000)
# or WIN_MIN_MB (default 2000) it stops the test load (the m_*.py scripts in WSL Ubuntu), not the server, logs it and
# exits 1. It ends by itself (exit 0) when the file docker/local/logs/guard-TAG.stop appears.
tag=${1:?TAG}; vmin=${2:-3000}; wmin=${3:-2000}
here=$(cd "$(dirname "$0")" && pwd)
log="$here/../logs/guard-$tag.txt"; stop="$here/../logs/guard-$tag.stop"
rm -f "$stop"
lowv=999999; loww=999999
while [ ! -e "$stop" ]; do
  a=$(MSYS_NO_PATHCONV=1 wsl -d podman-machine-default -u root -- sh /mnt/d/Strata/docker/local/tests/vm/mem_now.sh | tr -d '\r')
  w=$(powershell.exe -NoProfile -Command "[int]((Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory / 1024)" | tr -d '\r')
  [ -n "$a" ] && [ "$a" -lt "$lowv" ] && lowv=$a
  [ -n "$w" ] && [ "$w" -lt "$loww" ] && loww=$w
  echo "$(date +%H:%M:%S) VM available ${a} MB, Windows free ${w} MB (lowest ${lowv} / ${loww})" >> "$log"
  if { [ -n "$a" ] && [ "$a" -lt "$vmin" ]; } || { [ -n "$w" ] && [ "$w" -lt "$wmin" ]; }; then
    echo "$(date +%H:%M:%S) below ${vmin} MB (VM) or ${wmin} MB (Windows): stopping the test load" >> "$log"
    MSYS_NO_PATHCONV=1 wsl -d Ubuntu -- pkill -f "/mnt/d/Strata/docker/local/tests/m_" >> "$log" 2>&1
    exit 1
  fi
  sleep 5
done
echo "$(date +%H:%M:%S) done; lowest VM ${lowv} MB, Windows ${loww} MB" >> "$log"

#!/bin/bash
# RAM watchdog for the whole check (2026-12-31, "be mindful of ram, we don't want an oom"). Run from Git Bash beside
# run_all.sh:   docker/local/tests/check/mem_guard.sh [MIN_MB] [LOG]
# Every 15 s it reads the VM's available memory (read-only, vm/mem_now.sh). Below MIN_MB (default 3000, the user's line) it stops every
# chk-* container through the Windows podman client and exits 1. It exits 0 when no chk-* container has run for 2 minutes.
min=${1:-3000}
wmin=${WIN_MIN_MB:-2000}   # Windows' free RAM too: the VM's file cache counts as used there (WIN_MIN_MB, default 2000)
log=$(cygpath -m "${2:-$HOME/strata-check-out/mem-guard.txt}")
P=/c/Users/Tyr/AppData/Local/Programs/Podman/podman.exe
low=999999; idle=0
while true; do
  a=$(MSYS_NO_PATHCONV=1 wsl -d podman-machine-default -u root -- sh /mnt/d/Strata/docker/local/tests/vm/mem_now.sh | tr -d '\r')
  w=$(powershell.exe -NoProfile -Command "[int]((Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory / 1024)" | tr -d '\r')
  n=$("$P" ps --format "{{.Names}}" | grep -c '^chk-')
  [ -n "$a" ] && [ "$a" -lt "$low" ] && low=$a
  echo "$(date +%H:%M:%S) available ${a} MB (Windows free ${w} MB), ${n} check containers (lowest ${low} MB)" >> "$log"
  if { [ -n "$a" ] && [ "$a" -lt "$min" ]; } || { [ -n "$w" ] && [ "$w" -lt "$wmin" ]; }; then
    echo "$(date +%H:%M:%S) below ${min} MB in the VM or ${wmin} MB on Windows: stopping the check containers" >> "$log"
    "$P" ps --format "{{.Names}}" | grep '^chk-' | xargs -r "$P" stop -t 5 >> "$log" 2>&1
    exit 1
  fi
  if [ "$n" -eq 0 ]; then idle=$((idle + 1)); [ $idle -ge 8 ] && { echo "done; lowest ${low} MB" >> "$log"; exit 0; }; else idle=0; fi
  sleep 15
done

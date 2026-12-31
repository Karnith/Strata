# Read-only: count lines matching each fixed-string PATTERN in a volume's server log (ALL=1 whole log, else since the last start).
#   VOL=<volume> [ALL=1] sh note_count.sh PATTERN...
L=/var/lib/containers/storage/volumes/${VOL:-strata-qwen4-main-data}/_data/state/strata/runtime/launch-docker.server.log
n=1; [ -n "$ALL" ] || n=$(grep -an 'starting the engine' "$L" | tail -1 | cut -d: -f1)
for p in "$@"; do echo "$(tail -n +"$n" "$L" | grep -acF -- "$p")  $p"; done

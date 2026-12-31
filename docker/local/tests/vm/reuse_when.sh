# Read-only: for narrator thinking calls that reused exactly R tokens (or R0..R1), the first and last time they ran: the
# timestamp of the next "done:" line after each (no text).   VOL=<volume> R0=.. R1=.. sh reuse_when.sh
L=/var/lib/containers/storage/volumes/${VOL:-strata-qwen4-main-data}/_data/state/strata/runtime/launch-docker.server.log
awk -v r0="${R0:-6505}" -v r1="${R1:-6515}" '
/^\[strata\] trace:/ && /session=[^ ]*narrator/ && /effort=(low|medium|high)/ { if (match($0, / reused=[0-9]+/)) { u=substr($0,RSTART+8,RLENGTH-8)+0; if (u>=r0 && u<=r1) { want=1; cnt++ } } }
/^\[strata\] done:/ && want { if (match($0, /20[0-9][0-9]-[0-9][0-9]-[0-9][0-9] [0-9:]+/)) { ts=substr($0,RSTART,RLENGTH); if (!first) first=ts; last=ts; want=0 } }
END { printf "reused %s..%s: %d calls, first near %s, last near %s\n", r0, r1, cnt, first, last }' "$L"

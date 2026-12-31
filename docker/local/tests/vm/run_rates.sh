# Read-only: per engine start in a volume's server log: narrator calls with thinking (effort=low|medium|high on a
# *narrator session), thinking-budget wrap-ups, replies cut while still thinking, and the median reused share of the
# narrator calls (counts only).   VOL=<volume> sh run_rates.sh
L=/var/lib/containers/storage/volumes/${VOL:-strata-qwen4-main-data}/_data/state/strata/runtime/launch-docker.server.log
awk '
function flush() { if (seg && (nar || bud)) { printf "start %2d (line %7d): narrator thinking calls %4d, budget wrap-ups %4d, cut while thinking %3d, narrator reuse %%: median %s\n", seg, at, nar, bud, cut, med(); } }
function med(   i,j,t) { if (!n) return "-"; for (i=1;i<=n;i++) for (j=i+1;j<=n;j++) if (r[j]<r[i]) { t=r[i]; r[i]=r[j]; r[j]=t }; return sprintf("%.0f", r[int((n+1)/2)]) }
/starting the engine/ { flush(); seg++; at=NR; nar=0; bud=0; cut=0; n=0; delete r }
/^\[strata\] trace:/ && /session=[^ ]*narrator/ && /effort=(low|medium|high)/ {
  nar++; p=0; u=0; if (match($0, / prompt=[0-9]+/)) p=substr($0,RSTART+8,RLENGTH-8); if (match($0, / reused=[0-9]+/)) u=substr($0,RSTART+8,RLENGTH-8); if (p>0) r[++n]=100*u/p }
/thinking budget reached/ { bud++ }
/max tokens while still thinking/ { cut++ }
END { flush() }' "$L"

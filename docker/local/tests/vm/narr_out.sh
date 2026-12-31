# Read-only: since the last start (ALL=1: whole log), narrator calls with thinking: count, and the 10/50/90th percentile of
# out= (tokens made, thinking included), prompt= and the drafts accepted share (counts only).   VOL=<volume> [ALL=1] sh narr_out.sh
L=/var/lib/containers/storage/volumes/${VOL:-strata-qwen4-main-data}/_data/state/strata/runtime/launch-docker.server.log
n=1; [ -n "$ALL" ] || n=$(grep -an 'starting the engine' "$L" | tail -1 | cut -d: -f1)
tail -n +"$n" "$L" | grep -a '^\[strata\] trace:' | grep -aE 'session=[^ ]*narrator' | grep -aE 'effort=(low|medium|high)' | python3 -c '
import re,sys
o,p,d=[],[],[]
for l in sys.stdin:
    g=lambda k: re.search(" "+k+"=([0-9]+)",l)
    if g("out"): o.append(int(g("out").group(1)))
    if g("prompt"): p.append(int(g("prompt").group(1)))
    m=re.search(" drafts=([0-9]+)/([0-9]+)",l)
    if m and int(m.group(2)): d.append(100*int(m.group(1))/int(m.group(2)))
def q(v):
    v=sorted(v); return "-" if not v else "/".join(str(round(v[min(len(v)-1,int(len(v)*f))])) for f in (.1,.5,.9))
print(f"narrator thinking calls {len(o)}: out p10/p50/p90 {q(o)}; prompt {q(p)}; drafts accepted % {q(d)}")'

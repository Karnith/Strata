# Read-only: narrator calls with thinking that come after GAP or more other calls (the first call of a turn) versus
# those right after another narrator call (retries, next steps): count and reused tokens (p10/p50/p90), and the most
# common reused values (rounded to 10).  ALL=1 whole log, else since the last start.   VOL=<volume> [ALL=1] [GAP=5] sh narr_first.sh
L=/var/lib/containers/storage/volumes/${VOL:-strata-qwen4-main-data}/_data/state/strata/runtime/launch-docker.server.log
n=1; [ -n "$ALL" ] || n=$(grep -an 'starting the engine' "$L" | tail -1 | cut -d: -f1)
tail -n +"$n" "$L" | grep -a '^\[strata\] trace:' | python3 -c '
import re,sys,collections,os
gap=int(os.environ.get("GAP","5")); since=0; first=[]; next_=[]
for l in sys.stdin:
    nar=re.search(" session=[^ ]*narrator",l) and re.search(" effort=(low|medium|high)",l)
    if not nar: since+=1; continue
    p=int(re.search(" prompt=([0-9]+)",l).group(1)); u=int(re.search(" reused=([0-9]+)",l).group(1))
    (first if since>=gap else next_).append((p,u)); since=0
def q(v):
    v=sorted(v); return "-" if not v else "/".join(str(v[min(len(v)-1,int(len(v)*f))]) for f in (.1,.5,.9))
for name,v in (("first of a turn",first),("right after a narrator call",next_)):
    c=collections.Counter(round(u,-1) for _,u in v).most_common(4)
    print(f"{name:28s} {len(v):4d} calls  prompt p10/50/90 {q([p for p,_ in v])}  reused {q([u for _,u in v])}  common reused {c}")'

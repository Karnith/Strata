# Read-only: constrained calls (fixed=N in the trace) since the last start (ALL=1: whole log), per session kind: count,
# prompt tokens, reused tokens, the reused share, and how many reused nothing (counts only).   VOL=<volume> [ALL=1] sh check_reuse.sh
L=/var/lib/containers/storage/volumes/${VOL:-strata-qwen4-main-data}/_data/state/strata/runtime/launch-docker.server.log
n=1; [ -n "$ALL" ] || n=$(grep -an 'starting the engine' "$L" | tail -1 | cut -d: -f1)
tail -n +"$n" "$L" | grep -a '^\[strata\] trace:' | grep -aE ' fixed=[0-9]' | python3 -c '
import re,sys,collections
S=collections.defaultdict(lambda:[0,0,0,0,collections.Counter()])
for l in sys.stdin:
    s=re.search(" session=([^ ]*)",l).group(1); s=re.sub("^[0-9a-f]+:","ID:",s)
    p=int(re.search(" prompt=([0-9]+)",l).group(1)); u=int(re.search(" reused=([0-9]+)",l).group(1))
    a=S[s]; a[0]+=1; a[1]+=p; a[2]+=u; a[3]+=(u==0); a[4][u//1000*1000]+=1
for s,(c,p,u,z,h) in sorted(S.items(),key=lambda x:-x[1][0]):
    top=", ".join(f"{k}+:{v}" for k,v in sorted(h.items())[:6])
    print(f"{s:14s} calls {c:5d}  prompt {p:9d}  reused {u:9d}  share {100*u/max(1,p):5.1f}%  reused none {z:4d}  reused by 1k: {top}")'

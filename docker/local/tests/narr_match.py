"""storyai's narrator calls matched to the server's trace (2026-12-31): which calls were refused for repeating, and how
much each resumed from the cache, drafted and waited.  Counts only: storyai's table holds ids, times, outcomes and token
counts; the calls file is vm/narr_calls.sh's output.  The log keeps no reply ids, so a row matches the call with the same
completion tokens within 15 minutes.
    python3 -I narr_match.py CALLS_FILE IDS_TABLE.md [HOURS_TO_UTC=8]
"""
import re,sys,datetime as dt,statistics as st
calls_file, ids_file = sys.argv[1:3]
to_utc = float(sys.argv[3]) if len(sys.argv) > 3 else 8.0
calls=[]
for l in open(calls_file):
    f=l.split()
    if f[0]=="-": continue
    t=dt.datetime.strptime(f[0]+" "+f[1],"%Y-%m-%d %H:%M:%S")
    calls.append(dict(t=t,prompt=int(f[2]),reused=int(f[3]),out=int(f[4]),first=float(f[5]),acc=int(f[6]),off=int(f[7]),finish=f[8],slot=f[9],ctx=int(f[10])))
rows=[]
for l in open(ids_file, encoding="utf-8"):
    c=[x.strip() for x in l.strip().strip("|").split("|")]
    if len(c)<8 or not re.match(r"^[a-z]$",c[0]): continue
    t=dt.datetime.strptime(c[2].split(",")[0],"%Y-%m-%d %H:%M:%S")+dt.timedelta(hours=to_utc)
    rows.append(dict(run=c[0],turn=int(c[1]),t=t,outcome=c[4],reason=c[5],think=c[6],comp=c[7]))
used=set(); m=[]
for r in rows:
    if not r["comp"].isdigit(): continue
    cand=[(abs((c["t"]-r["t"]).total_seconds()),i) for i,c in enumerate(calls) if c["out"]==int(r["comp"]) and i not in used and abs((c["t"]-r["t"]).total_seconds())<900]
    if cand:
        d,i=min(cand); used.add(i); r["c"]=calls[i]; r["lag"]=(r["t"]-calls[i]["t"]).total_seconds(); m.append(r)
print(f"storyai rows {len(rows)}, with completion tokens {sum(1 for r in rows if r['comp'].isdigit())}, matched {len(m)}; lag s min/med/max",
      min(r['lag'] for r in m), st.median(r['lag'] for r in m), max(r['lag'] for r in m))
def grp(r):
    if r["reason"]=="reply_repeated": return "repeated ("+r["outcome"]+")"
    if r["outcome"]=="done": return "accepted clean"
    return "other ("+r["outcome"]+")"
G={}
for r in m: G.setdefault(grp(r),[]).append(r)
def q(v): v=sorted(v); return "/".join(str(round(v[min(len(v)-1,int(len(v)*f))])) for f in (.1,.5,.9)) if v else "-"
print("group: n | prompt p10/50/90 | reused | reused% | resumed>0 share | first s | drafts acc% | ctx")
for k,v in sorted(G.items()):
    print(f"{k}: {len(v)} | {q([r['c']['prompt'] for r in v])} | {q([r['c']['reused'] for r in v])} | {q([100*r['c']['reused']/r['c']['prompt'] for r in v])} | "
          f"{sum(1 for r in v if r['c']['reused']>0)}/{len(v)} | {q([r['c']['first'] for r in v])} | {q([100*r['c']['acc']/max(1,r['c']['off']) for r in v])} | {q([r['c']['ctx'] for r in v])}")
# by reuse kind
print("\nby reuse: n repeated-share")
def kind(c):
    if c["reused"]==0: return "none"
    if c["reused"]<7000: return "system only (<7000)"
    return "more (>=7000)"
K={}
for r in m: K.setdefault(kind(r["c"]),[]).append(r)
for k,v in K.items(): print(f"{k}: {len(v)}, refused for repeating {sum(1 for r in v if r['reason']=='reply_repeated')} ({round(100*sum(1 for r in v if r['reason']=='reply_repeated')/len(v))}%)")

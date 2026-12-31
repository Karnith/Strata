# Read-only: every narrator call with thinking since the last start (ALL=1: whole log), one line each, counts only:
#   done-time(UTC) prompt reused out first(s) drafts-accepted drafts-offered finish slot ctx-used
#   VOL=<volume> [ALL=1] sh narr_calls.sh
L=/var/lib/containers/storage/volumes/${VOL:-strata-qwen4-0248-data}/_data/state/strata/runtime/launch-docker.server.log
n=1; [ -n "$ALL" ] || n=$(grep -an 'starting the engine' "$L" | tail -1 | cut -d: -f1)
tail -n +"$n" "$L" | grep -a '^\[strata\] \(trace:\|done:\)' | python3 -c '
import re,sys
t=None
for l in sys.stdin:
    if l.startswith("[strata] trace:"):
        t=l if re.search(r"session=[^ ]*narrator",l) and re.search(r"effort=(low|medium|high)",l) else None
        continue
    if t is None: continue
    m=re.search(r", (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\]",l)
    g=lambda k: (re.search(" "+k+"=([^ ]+)",t) or [None,"-"])[1]
    d=re.search(r" drafts=(\d+)/(\d+)",t)
    print(m.group(1) if m else "-", g("prompt"), g("reused"), g("out"), g("first"), d.group(1) if d else "-", d.group(2) if d else "-", g("finish"), g("slot"), g("ctx").split("/")[0])
    t=None'

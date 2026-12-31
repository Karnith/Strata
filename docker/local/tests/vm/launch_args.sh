# Read-only: the engine arguments in a volume's launch state (state/strata/launch/docker.json), one list per key that holds
# a list of flags, flags joined on one line (key-like values masked).   VOL=<volume> sh launch_args.sh
F=/var/lib/containers/storage/volumes/${VOL:-strata-qwen4-main-data}/_data/state/strata/launch/docker.json
python3 - "$F" <<'PY'
import json,re,sys
d=json.load(open(sys.argv[1]))
def walk(o,p=""):
    if isinstance(o,dict):
        for k,v in o.items(): walk(v,p+k+".")
    elif isinstance(o,list) and o and all(isinstance(x,str) for x in o) and any(x.startswith("--") for x in o):
        s=" ".join(o); s=re.sub(r"(--api-key\s+)\S+",r"\1***",s); print(p.rstrip("."),":",s[:900])
walk(d)
PY

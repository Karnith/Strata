# Read-only: the difference between two volumes' copies of one config file, key-like values masked.
#   A=<volume> B=<volume> F=<path inside the volume> sh cfg_diff.sh
R=/var/lib/containers/storage/volumes
m() { python3 -c '
import json,sys,re
d=json.load(open(sys.argv[1]))
def mask(o):
    if isinstance(o,dict): return {k:("***" if re.search("key|token|secret|password",k,re.I) and isinstance(v,str) else mask(v)) for k,v in o.items()}
    if isinstance(o,list): return [mask(x) for x in o]
    return o
print(json.dumps(mask(d),indent=1,sort_keys=True))' "$1"; }
m "$R/$A/_data/$F" > /tmp/cfgA.$$; m "$R/$B/_data/$F" > /tmp/cfgB.$$
diff /tmp/cfgA.$$ /tmp/cfgB.$$; rm -f /tmp/cfgA.$$ /tmp/cfgB.$$

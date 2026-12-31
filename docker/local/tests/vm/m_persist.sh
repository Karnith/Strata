D=/var/lib/containers/storage/volumes/strata-qwen4-main-data/_data
grep -rl "prompt-cache-root" $D --include=*.json 2>/dev/null | head
for f in $(grep -rl "prompt-cache-root" $D --include=*.json 2>/dev/null | head -3); do echo "== $f"; python3 -c "import json,sys;d=json.load(open(sys.argv[1]));
def walk(o,p=''):
  if isinstance(o,dict):
    for k,v in o.items():
      if k in ('extra','set','advanced'): print(p+k, json.dumps(v)[:300])
      walk(v,p+k+'.')
walk(d)" $f 2>/dev/null || grep -o '"extra"[^}]*}' $f | head -3; done

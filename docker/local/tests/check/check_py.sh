#!/bin/sh
# One shard of a Python step of tools/check, on a clone of the repository at COMMIT (the tree as committed, LF endings).
#   check_py.sh STEP SHARD NSHARDS COMMIT      STEP: py-tests | py-serve | py-tools | snapshot
# /src: the repository, read-only.  /out: logs.  The node image runs the snapshot step (it needs Node).
set -u
step=$1; k=$2; n=$3; commit=$4
tag="$step-$k"
if command -v apt-get >/dev/null; then
  apt-get update -qq >/dev/null 2>&1
  extra=""; [ -x /usr/local/bin/python3 ] || extra="python3-venv python3-pip"   # (the node image: Debian's python)
  apt-get install -y -qq git curl procps pciutils $extra >/dev/null 2>&1
fi
git config --global --add safe.directory '*'
git clone -q --no-hardlinks /src /work && cd /work && git checkout -q "$commit" || { echo "$tag: clone failed"; exit 2; }
python3 -m venv /venv && . /venv/bin/activate
pip install -q -r terminal/requirements.txt -r terminal/requirements-dev.txt "jsonschema>=4.23,<5" > /out/pip-$tag.log 2>&1 || { echo "$tag: pip failed"; tail -5 /out/pip-$tag.log; exit 2; }
export PYTHONDONTWRITEBYTECODE=1
cd /work/terminal
case $step in
  py-tests) files=$(find tests -name 'test_*.py' -not -path 'tests/snapshot/*' | sort | awk -v k="$k" -v n="$n" '(NR-1)%n==k');;
  py-serve) files=$(find serve -name 'test_*.py' | sort | awk -v k="$k" -v n="$n" '(NR-1)%n==k');;
  py-tools) files="$(ls tools/test_*.py) $(ls ../tools/test_*.py)";;
  snapshot) node --version; files=$(find tests/snapshot -name 'test_*.py' | sort | awk -v k="$k" -v n="$n" '(NR-1)%n==k');;
esac
# Known upstream hangs (2026-12-31: serve/test_vision_workdir.py waits forever on its fake reader, on upstream main too):
# left out of the shard and run alone under a time limit, so a hang costs minutes, not the step's 90.
HANGS="serve/test_vision_workdir.py"
for f in $HANGS; do files=$(echo "$files" | tr ' ' '\n' | grep -vx "$f" | tr '\n' ' '); done
start=$(date +%s)
python -m pytest $files -q -p no:cacheprovider -rfE > /out/$tag.log 2>&1
rc=$?
if [ "$step" = py-serve ] && [ "$k" = 0 ]; then
  for f in $HANGS; do timeout 300 python -m pytest "$f" -q -p no:cacheprovider -rfE > /out/$tag-hang.log 2>&1
    echo "$f alone: rc=$? (124 = still hangs) $(tail -1 /out/$tag-hang.log)" >> /out/$tag.log; done
fi
echo "$tag: rc=$rc in $(( $(date +%s) - start )) s: $(tail -1 /out/$tag.log)"

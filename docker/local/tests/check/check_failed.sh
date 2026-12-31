#!/bin/sh
# Runs a list of pytest ids (one per line, as "FAILED <id>" or "<id>", from terminal/) on a clone at COMMIT, to tell
# upstream's own failures from the fork's.   check_failed.sh LIST_FILE COMMIT TAG     (LIST_FILE under /out)
set -u
list=$1; commit=$2; tag=$3
apt-get update -qq >/dev/null 2>&1; apt-get install -y -qq git curl procps pciutils >/dev/null 2>&1
git config --global --add safe.directory '*'
git clone -q --no-hardlinks /src /work && cd /work && git checkout -q "$commit" || { echo "$tag: clone failed"; exit 2; }
python3 -m venv /venv && . /venv/bin/activate
pip install -q -r terminal/requirements.txt -r terminal/requirements-dev.txt "jsonschema>=4.23,<5" > /out/pip-$tag.log 2>&1 || { echo "$tag: pip failed"; exit 2; }
export PYTHONDONTWRITEBYTECODE=1
cd /work/terminal
ids=$(sed 's/^FAILED //; s/^ERROR //; s/\r$//' "/out/$list" | sort -u)
python -m pytest $ids -q -p no:cacheprovider -rfE > /out/$tag.log 2>&1
echo "$tag: rc=$? $(tail -1 /out/$tag.log)"

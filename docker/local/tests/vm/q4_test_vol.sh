set -e
# NEWVOL=<volume> (default strata-qwen4-0248-data). Lays out a Qwen4 test volume once (made for 0.2.47 and 0.2.48 on 2026-12-31). strata-qwen4-main-data (image e2's) is only read: cp -a of the
# small .done marks and the tokenizer folders. The model files are symlinks to /models (llm-models, read-only in the
# container); the new version makes its own conversion of the dense half at the first start.
V=/var/lib/containers/storage/volumes
SRC=$V/strata-qwen4-main-data/_data/Strata-data
NEW=$V/${NEWVOL:-strata-qwen4-0248-data}/_data
[ -d "$NEW" ] || { echo "no volume"; exit 1; }
[ -z "$(ls -A $NEW)" ] || { echo "volume not empty: stop"; ls -la $NEW; exit 1; }
M=/models/Qwen4-35B-A3B
D=$NEW/Strata-data/models/qwen4-35b-a3b
mkdir -p $D $NEW/Strata-data/packs
for f in Qwen4-35B-A3B-Balanced.strata Qwen4-35B-A3B-PLE-Q8_0.gguf Qwen4-35B-A3B-MTP.strata Qwen4-35B-A3B-Vision.strata; do
  ln -s $M/$f $D/$f
  cp -a $SRC/models/qwen4-35b-a3b/$f.done $D/
done
cp -a $SRC/packs/qwen4-35b-a3b-balanced $NEW/Strata-data/packs/
chown -R --reference=$SRC $NEW/Strata-data
find $NEW -printf '%y %s %u %p %l\n' | sed "s#$NEW/##" | sort -k4
du -sh $NEW

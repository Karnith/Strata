set -e
# Lays out the new test volume. strata-data is only read (cp -a of small files); the big files are symlinks to /models (llm-models, read-only in the container).
SRC=/var/lib/containers/storage/volumes/strata-data/_data/Strata-data
NEW=/var/lib/containers/storage/volumes/strata-flashnext-main-data/_data
[ -d "$NEW" ] || { echo "no volume"; exit 1; }
[ -z "$(ls -A $NEW)" ] || { echo "volume not empty: stop"; ls -la $NEW; exit 1; }
M=/models/Qwen3.8-Flash-Next/prepared-iq3_xxs
D=$NEW/Strata-data
mkdir -p $D/packs/iq3_xxs $D/mtp/rt
ln -s $M/pack-experts.bin $D/packs/iq3_xxs/experts.bin
ln -s $M/pack-dense.bin   $D/packs/iq3_xxs/dense.bin
cp -a $SRC/packs/iq3_xxs/conversions.json $SRC/packs/iq3_xxs/experts.bin.src.json $SRC/packs/iq3_xxs/index.txt $SRC/packs/iq3_xxs/native_experts.txt $SRC/packs/iq3_xxs/tokenizer $D/packs/iq3_xxs/
ln -s $M/mtp-q2_0.gguf $D/mtp/mtp-q2_0.gguf
cp -a $SRC/mtp/mtp-inventory.json $SRC/mtp/mtp-inventory.md $SRC/mtp/mtp-manifest.json $SRC/mtp/mtp-q2_0.gguf.report.json $D/mtp/
ln -s $M/mtp-rt-experts.bin $D/mtp/rt/experts.bin
ln -s $M/mtp-rt-dense.bin   $D/mtp/rt/dense.bin
cp -a $SRC/mtp/rt/dense.txt $SRC/mtp/rt/draft_vocab.bin $D/mtp/rt/
find $D -printf '%y %s %p %l\n' | sed "s#$NEW/##" | sort -k3
du -sh $NEW

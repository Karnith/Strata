V=/var/lib/containers/storage/volumes
find $V/strata-data/_data/Strata-data/models $V/strata-data/_data/Strata-data/dflash2 -maxdepth 2 -printf '%y %s %p\n' | sed "s#$V/##"
find $V/llm-models/_data/Qwen3.8-Flash-Next -maxdepth 2 -printf '%y %s %p\n' | sed "s#$V/##"
cat $V/strata-data/_data/Strata-data/packs/iq3_xxs/experts.bin.src.json; echo
cat $V/strata-data/_data/Strata-data/packs/iq3_xxs/conversions.json; echo
ls -lan $V/strata-qwen4-main-data/_data/ $V/strata-qwen4-main-data/_data/Strata-data | head -20

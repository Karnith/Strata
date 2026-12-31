set -e
# Hard links of strata-data's five big prepared Flash-Next files into llm-models (one copy on disk). Only ln: strata-data is read, never written.
D=/var/lib/containers/storage/volumes/strata-data/_data/Strata-data
LLM=/var/lib/containers/storage/volumes/llm-models/_data
P=$LLM/Qwen3.8-Flash-Next/prepared-iq3_xxs
[ "$(stat -c %d $D/packs/iq3_xxs/experts.bin)" = "$(stat -c %d $LLM)" ] || { echo "not one filesystem: stop"; exit 1; }
mkdir -p "$P"
link() { [ -e "$P/$2" ] || ln "$D/$1" "$P/$2"; echo "$2 inode $(stat -c %i "$D/$1")=$(stat -c %i "$P/$2") links $(stat -c %h "$P/$2") size $(stat -c %s "$P/$2")"; }
link packs/iq3_xxs/experts.bin pack-experts.bin
link packs/iq3_xxs/dense.bin   pack-dense.bin
link mtp/mtp-q2_0.gguf         mtp-q2_0.gguf
link mtp/rt/experts.bin        mtp-rt-experts.bin
link mtp/rt/dense.bin          mtp-rt-dense.bin
ls -la "$P"; df -h /var/lib/containers | tail -1

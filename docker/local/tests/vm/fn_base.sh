# Read-only: a listing of strata-data's prepared Flash-Next files (type, size, mtime, inode, links) and the run config's hash.
V=/var/lib/containers/storage/volumes/strata-data/_data
D=$V/Strata-data
echo "device strata-data $(stat -c %d $D/packs) llm-models $(stat -c %d /var/lib/containers/storage/volumes/llm-models/_data)"
find $D/packs $D/mtp -printf '%y %s %T@ %i %n %p\n' | grep -v '/mtp/tensors/' | sed "s#$V/##" | sort -k6
echo "tensors: $(find $D/mtp/tensors -type f | wc -l) files, $(du -sb $D/mtp/tensors | cut -f1) bytes, newest $(find $D/mtp/tensors -printf '%T@\n' | sort -n | tail -1)"
echo "dirs: $(find $D -maxdepth 1 | sed "s#$V/##" | sort | tr '\n' ' ')"
sha256sum $V/install/strata-iq3_xxs.json | sed "s#$V/##"
stat -c '%s %Y %n' $V/install/strata-iq3_xxs.json | sed "s#$V/##"

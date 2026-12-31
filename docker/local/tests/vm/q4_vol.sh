# Read-only: what strata-qwen4-main-data (image e2's volume) holds, with sizes, inodes and link counts.
V=/var/lib/containers/storage/volumes
D=$V/strata-qwen4-main-data/_data
du -sh $D 2>/dev/null
find $D -maxdepth 4 -not -path "*/state/*" -printf '%y %10s %i %n %TY-%Tm-%Td %p -> %l\n' | sed "s#$D/##" | head -80
du -sh $D/* 2>/dev/null
find $D -path "*models*" -type f -size +100M -printf '%s %i %n %p\n' | sed "s#$D/##"

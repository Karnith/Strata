# Read-only: the finish marks (<file>.done) of a volume's Qwen4 model folder: file name and the SHA-256 they record (no other content).   VOL=<volume> sh done_marks.sh
D=/var/lib/containers/storage/volumes/${VOL:-strata-qwen4-main-data}/_data
find "$D" -maxdepth 4 -name '*.done' -path '*qwen4*' 2>/dev/null | while read -r f; do echo "${f#$D/}: $(grep -o 'sha256 [0-9a-f]*' "$f" | cut -c1-24)"; done

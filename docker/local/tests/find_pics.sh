# Read-only: folders of pictures (over 200 KB) under a directory, with counts and sizes; no names of files, no contents.
#   wsl -d Ubuntu -- sh /mnt/d/Strata/docker/local/tests/find_pics.sh DIR
cd "${1:?DIR}" || exit 2
find . -path ./node_modules -prune -o -path ./.git -prune -o -path ./.venv -prune -o -type f \
  \( -iname '*.png' -o -iname '*.jpg' -o -iname '*.jpeg' -o -iname '*.webp' \) -size +200k -printf '%s %h\n' 2>/dev/null \
  | awk '{n[$2]++; s[$2]+=$1} END {for (d in n) printf "%5d files %8.1f MB  %s\n", n[d], s[d]/1048576, d}' | sort -rn | head -15

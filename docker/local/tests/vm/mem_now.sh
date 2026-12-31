# Read-only: the VM's available memory in MB (one number).
awk '/MemAvailable/ {print int($2/1024)}' /proc/meminfo

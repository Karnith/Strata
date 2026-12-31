# Read-only: records the Windows host's memory every second beside vm/mem_trace.sh (2026-12-31). WSL may use up to 54-56 GB;
# the VM's file cache counts as used on Windows (vmmemWSL's working set) while Linux counts it as available, so Windows can be
# the side that runs short. Run from Git Bash:
#   powershell.exe -NoProfile -File docker/local/tests/host_mem_trace.ps1 TAG [MAX_S]
# Every second: seconds, Windows free MB, committed MB (of the commit limit), vmmemWSL working set MB. It ends when
# vm/mem_trace.sh writes its summary (mem-TAG.txt ends with "# TAG:") or after MAX_S, and prints its own summary.
param([Parameter(Mandatory = $true)][string]$Tag, [int]$MaxS = 1800)
$logs = Join-Path $PSScriptRoot "..\logs"
New-Item -ItemType Directory -Force -Path $logs | Out-Null
$out = Join-Path $logs "host-mem-$Tag.txt"
$vmlog = Join-Path $logs "mem-$Tag.txt"
"# s windows_free_mb committed_mb commit_limit_mb vmmemwsl_mb   ($(Get-Date -Format 'yyyy-MM-dd HH:mm:ss'))" | Set-Content $out
$t0 = Get-Date; $low = [int]::MaxValue; $lowT = 0; $peakVm = 0; $peakCommit = 0
while ($true) {
    $s = [int]((Get-Date) - $t0).TotalSeconds
    $o = Get-CimInstance Win32_OperatingSystem
    $free = [int]($o.FreePhysicalMemory / 1024)
    $limit = [int]($o.TotalVirtualMemorySize / 1024)
    $commit = [int](($o.TotalVirtualMemorySize - $o.FreeVirtualMemory) / 1024)
    $vm = (Get-Process -Name VmmemWSL, vmmem -ErrorAction SilentlyContinue | Measure-Object WorkingSet64 -Sum).Sum
    $vm = [int]($vm / 1MB)
    "$s $free $commit $limit $vm" | Add-Content $out
    if ($free -lt $low) { $low = $free; $lowT = $s }
    if ($vm -gt $peakVm) { $peakVm = $vm }
    if ($commit -gt $peakCommit) { $peakCommit = $commit }
    if ($s -ge $MaxS) { break }
    if ((Test-Path $vmlog) -and ((Get-Content $vmlog -Tail 1) -like "# ${Tag}:*")) { break }
    Start-Sleep -Seconds 1
}
$first = (Get-Content $out)[1].Split(" ")[1]
$sum = "# ${Tag} (Windows): free before $first MB; lowest $low MB at $lowT s; at the end $free MB; vmmemWSL peak $peakVm MB; committed peak $peakCommit of $limit MB"
$sum | Add-Content $out
$sum

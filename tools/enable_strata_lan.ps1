<#
Allow Strata TCP 8089 from this PC's home subnet through Windows and WSL firewalls.
Run in Administrator PowerShell. -WhatIf previews the rules without elevation.
-Remove removes only the two rules owned by this script.
The Strata server must retain its API key when exposed on the LAN.
#>
[CmdletBinding(SupportsShouldProcess=$true, ConfirmImpact='Medium')]
param([switch]$Remove)

$ErrorActionPreference = 'Stop'
$ruleNames = @('Strata-LAN-8089-Windows', 'Strata-LAN-8089-WSL')
$subnet = '192.168.1.0/24'
$wslCreator = '{40E0AC32-46A5-438A-A0B2-2B479E8F2E90}'
$resultPath = Join-Path (Split-Path $PSScriptRoot -Parent) '.strata-lan-result.json'

if ($WhatIfPreference) {
    $action = if ($Remove) { 'Remove the two Strata LAN rules' } else {
        "Allow inbound TCP 8089 from ${subnet}: Windows Private profile and WSL VM creator $wslCreator"
    }
    $null = $PSCmdlet.ShouldProcess(($ruleNames -join ', '), $action)
    return
}

$principal = [Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Windows requires Administrator privileges. Open PowerShell as Administrator and run this script again.'
}

try {
    if ($Remove) {
        if ($PSCmdlet.ShouldProcess(($ruleNames -join ', '), 'Remove Strata LAN firewall rules')) {
            Get-NetFirewallRule -Name $ruleNames[0] -ErrorAction SilentlyContinue | Remove-NetFirewallRule
            Get-NetFirewallHyperVRule -Name $ruleNames[1] -ErrorAction SilentlyContinue | Remove-NetFirewallHyperVRule
        }
    } else {
        $windowsRule = @{
            Name = $ruleNames[0]; DisplayName = 'Strata LAN TCP 8089 (Windows)'
            Direction = 'Inbound'; Action = 'Allow'; Enabled = 'True'
            Profile = 'Private'; Protocol = 'TCP'; LocalPort = 8089
            RemoteAddress = $subnet
        }
        $wslRule = @{
            Name = $ruleNames[1]; DisplayName = 'Strata LAN TCP 8089 (WSL)'
            Direction = 'Inbound'; Action = 'Allow'; Enabled = 'True'
            VMCreatorId = $wslCreator; Protocol = 'TCP'; LocalPorts = '8089'
            RemoteAddresses = $subnet
        }
        if ($PSCmdlet.ShouldProcess($ruleNames[0], "Allow TCP 8089 from $subnet on the Private profile")) {
            if (Get-NetFirewallRule -Name $ruleNames[0] -ErrorAction SilentlyContinue) {
                Set-NetFirewallRule @windowsRule | Out-Null
            } else { New-NetFirewallRule @windowsRule | Out-Null }
        }
        if ($PSCmdlet.ShouldProcess($ruleNames[1], "Allow TCP 8089 from $subnet into WSL")) {
            if (Get-NetFirewallHyperVRule -Name $ruleNames[1] -ErrorAction SilentlyContinue) {
                Set-NetFirewallHyperVRule @wslRule | Out-Null
            } else { New-NetFirewallHyperVRule @wslRule | Out-Null }
        }
        $windows = Get-NetFirewallRule -Name $ruleNames[0]
        $wsl = Get-NetFirewallHyperVRule -Name $ruleNames[1]
        if ([string]$windows.Action -ne 'Allow' -or [string]$wsl.Action -ne 'Allow') {
            throw 'The resulting rules do not allow traffic.'
        }
    }
    [ordered]@{success=$true; removed=[bool]$Remove; port=8089; subnet=$subnet;
        completed_at=(Get-Date).ToString('o')} | ConvertTo-Json | Set-Content -LiteralPath $resultPath -Encoding UTF8
    Write-Host $(if ($Remove) { 'Strata LAN rules removed.' } else { "Strata TCP 8089 allowed from $subnet. Retry from the other LAN device; no model restart is needed." })
} catch {
    [ordered]@{success=$false; error=$_.Exception.Message; completed_at=(Get-Date).ToString('o')} |
        ConvertTo-Json | Set-Content -LiteralPath $resultPath -Encoding UTF8
    throw
}

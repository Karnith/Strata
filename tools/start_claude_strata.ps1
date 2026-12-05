<#
Launch Claude Code against the local Strata container, with bounded output and
early compaction. Run from the repository you want Claude Code to work on.
The proposed server profile must be applied separately for a hard thinking cap.
#>
param(
    [ValidateRange(2048,64000)][int]$OutputTokens = 32768,
    [ValidateRange(1024,32768)][int]$ThinkingTokens = 16384,
    [switch]$DryRun,
    [Parameter(ValueFromRemainingArguments=$true)][string[]]$ClaudeArgs
)
$ErrorActionPreference = 'Stop'
if ($ThinkingTokens -ge $OutputTokens) { throw 'ThinkingTokens must be below OutputTokens.' }
$strataWorkspace = Split-Path $PSScriptRoot -Parent
$key = $env:STRATA_API_KEY
if (-not $key) {
    $envFile = Join-Path $strataWorkspace '.env'
    if (Test-Path -LiteralPath $envFile) {
        $keyLine = Get-Content -LiteralPath $envFile | Where-Object { $_ -match '^\s*STRATA_API_KEY\s*=' } | Select-Object -First 1
        if ($keyLine) { $key = ($keyLine -replace '^\s*STRATA_API_KEY\s*=\s*','').Trim().Trim('"').Trim("'") }
    }
}
if (-not $key) { throw 'Set STRATA_API_KEY or add it to the Strata workspace .env file.' }
$versionText = (& claude --version | Out-String).Trim()
if ($LASTEXITCODE -ne 0 -or $versionText -notmatch '(\d+\.\d+\.\d+)') { throw 'Could not read the installed Claude Code version.' }
$claudeVersion = [version]$Matches[1]
$modernCompaction = $claudeVersion -ge [version]'2.1.223'
$settings = [ordered]@{
    ANTHROPIC_BASE_URL = 'http://127.0.0.1:8089'
    ANTHROPIC_AUTH_TOKEN = $key
    ANTHROPIC_MODEL = 'claude-sonnet-4-5'
    ANTHROPIC_DEFAULT_SONNET_MODEL = 'claude-sonnet-4-5'
    ANTHROPIC_DEFAULT_OPUS_MODEL = 'claude-sonnet-4-5'
    ANTHROPIC_DEFAULT_HAIKU_MODEL = 'claude-sonnet-4-5'
    CLAUDE_CODE_MAX_OUTPUT_TOKENS = [string]$OutputTokens
    MAX_THINKING_TOKENS = [string]$ThinkingTokens
    CLAUDE_CODE_EFFORT_LEVEL = 'high'
    CLAUDE_AUTOCOMPACT_PCT_OVERRIDE = $(if ($modernCompaction) { '90' } else { '50' })
    # Headroom for the 32K output cap under the measured 204,800-token server limit.
    CLAUDE_CODE_AUTO_COMPACT_WINDOW = $(if ($modernCompaction) { '180000' } else { $null })
    # Clear a shell-level override that would defeat early compaction.
    DISABLE_COMPACT = $null
    CLAUDE_CODE_DISABLE_UNKNOWN_MODEL_WINDOW_ENFORCEMENT = $null
}
if ($DryRun) {
    [ordered]@{
        claude_version = [string]$claudeVersion
        base_url = $settings.ANTHROPIC_BASE_URL
        request_model = $settings.ANTHROPIC_MODEL
        actual_model = 'Strata Qwen3.8-Flash-Next IQ3_XXS'
        output_tokens = $OutputTokens
        client_thinking_tokens = $ThinkingTokens
        server_thinking_cap_requires_profile = $true
        compaction_percent = $settings.CLAUDE_AUTOCOMPACT_PCT_OVERRIDE
        compaction_window = $settings.CLAUDE_CODE_AUTO_COMPACT_WINDOW
        credential_available = $true
        working_directory = (Get-Location).Path
    } | ConvertTo-Json
    return
}
$previous = @{}
try {
    foreach ($name in $settings.Keys) {
        $previous[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
        [Environment]::SetEnvironmentVariable($name, $settings[$name], 'Process')
    }
    Write-Host "Claude Code $claudeVersion -> Strata at $($settings.ANTHROPIC_BASE_URL); high effort, $OutputTokens output limit."
    Write-Host 'The Claude model name selects the client protocol; Strata answers with Qwen.'
    & claude --model claude-sonnet-4-5 --settings '{"alwaysThinkingEnabled":true}' @ClaudeArgs
    if ($LASTEXITCODE -ne 0) { throw "Claude Code exited with code $LASTEXITCODE." }
}
finally {
    foreach ($name in $previous.Keys) {
        [Environment]::SetEnvironmentVariable($name, $previous[$name], 'Process')
    }
}

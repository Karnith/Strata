param(
    [Parameter(Mandatory=$true)][string]$CodeFile,
    [Parameter(Mandatory=$true)][string]$OutFile
)
$ErrorActionPreference = 'Stop'
$checkerPath = Join-Path $PSScriptRoot 'check_generated.py'
$payload = [ordered]@{
    checker = Get-Content -LiteralPath $checkerPath -Raw
    code = Get-Content -LiteralPath $CodeFile -Raw
} | ConvertTo-Json -Compress
$wrapper = @'
import json, pathlib, subprocess, sys
p = json.load(sys.stdin)
pathlib.Path('/tmp/check_generated.py').write_text(p['checker'], encoding='utf-8')
pathlib.Path('/tmp/generated_code.py').write_text(p['code'], encoding='utf-8')
try:
    r = subprocess.run([sys.executable, '-I', '/tmp/check_generated.py', '/tmp/generated_code.py'],
                       capture_output=True, text=True, timeout=90)
    try:
        result = json.loads(r.stdout)
    except ValueError:
        result = {'checker_returncode': r.returncode, 'stdout_tail': r.stdout[-6000:],
                  'stderr_tail': r.stderr[-6000:]}
    print(json.dumps(result))
except subprocess.TimeoutExpired:
    print(json.dumps({'sandbox_timeout_s': 90}))
'@
$output = $payload | podman run --rm -i --network none --read-only --tmpfs /tmp:rw,size=64m --memory 512m --cpus 2 --pids-limit 64 --pull never -e NVIDIA_VISIBLE_DEVICES=void --entrypoint /opt/strata/.venv/bin/python strata:latest -c $wrapper
if ($LASTEXITCODE -ne 0) { throw "Isolated check container failed with exit code $LASTEXITCODE" }
$result = ($output -join "`n") | ConvertFrom-Json
$result | ConvertTo-Json -Depth 20 | Set-Content -LiteralPath $OutFile -Encoding UTF8
[ordered]@{
    syntax_valid = $result.syntax_valid
    declared_test_methods = $result.declared_test_methods
    required_functions = $result.required_functions
    independent_passed = $result.independent_checks.passed
    independent_total = $result.independent_checks.total
} | ConvertTo-Json -Depth 4

param(
    [Parameter(Mandatory = $true)]
    [string]$BinaryPath,
    [string]$WiredTigerDLLPath = 'pkg/storage/wiredtiger/lib/windows_amd64/wiredtiger.dll'
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$binary = (Resolve-Path -LiteralPath $BinaryPath).Path
$expectedHash = (Get-FileHash -LiteralPath $WiredTigerDLLPath -Algorithm SHA256).Hash
$tempRoot = $env:RUNNER_TEMP
if (-not $tempRoot) { $tempRoot = [System.IO.Path]::GetTempPath() }
$testDir = Join-Path $tempRoot ('lionsql-standalone-' + [Guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $testDir | Out-Null
Copy-Item -LiteralPath $binary -Destination (Join-Path $testDir 'lionsql.exe')

# Use a fresh cache and working directory so an adjacent/cached DLL cannot mask
# a missing embedded payload. CI owns and cleans the runner's temporary folder.
$previousLocalAppData = $env:LOCALAPPDATA
Push-Location $testDir
try {
    $env:LOCALAPPDATA = Join-Path $testDir 'appdata'
    & (Join-Path $testDir 'lionsql.exe') version
    if ($LASTEXITCODE -ne 0) { throw 'Standalone executable failed without an adjacent DLL' }

    $extracted = Join-Path $env:LOCALAPPDATA 'LionSQL/bin/wiredtiger.dll'
    if (-not (Test-Path -LiteralPath $extracted -PathType Leaf)) {
        throw 'The standalone executable did not extract its embedded WiredTiger DLL'
    }
    if ((Get-FileHash -LiteralPath $extracted -Algorithm SHA256).Hash -ne $expectedHash) {
        throw 'The embedded DLL does not match the WiredTiger DLL built from source'
    }

    $doctorOutput = & (Join-Path $testDir 'lionsql.exe') doctor
    $doctorExitCode = $LASTEXITCODE
    $doctorOutput | Write-Host
    if ($doctorExitCode -ne 0) { throw 'Standalone executable failed its diagnostic checks' }
    # Doctor treats some native engine initialization errors as warnings, so its
    # exit code alone cannot prove that the extracted DLL was loaded successfully.
    if (($doctorOutput -join "`n") -notmatch 'WiredTiger B\+Tree Engine.*\[OK\]') {
        throw 'Standalone executable did not pass the native WiredTiger storage check'
    }
    Write-Host 'Verified: the EXE alone extracts and uses the source-built WiredTiger DLL.'
} finally {
    $env:LOCALAPPDATA = $previousLocalAppData
    Pop-Location
}

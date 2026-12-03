param(
    [Parameter(Mandatory)][string]$SourceFirmware,
    [string]$BuildDirectory = '',
    [string]$PythonPath = '',
    [string]$LlvmBin = '',
    [string]$QemuCheckout = '',
    [string]$QemuWorkDirectory = '',
    [string]$QemuArchive = ''
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

function Invoke-Checked([string]$Executable, [string[]]$Arguments) {
    & $Executable @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Executable failed with exit code $LASTEXITCODE" }
}

$SourceFirmware = (Resolve-Path -LiteralPath $SourceFirmware).Path
if ($PythonPath) { $PythonPath = (Resolve-Path -LiteralPath $PythonPath).Path }
$stockHash = '07cf19513ada5b770caec4cfc3531a6734c48aede28dcec037f0f8374ef441a2'
if ((Get-FileHash -LiteralPath $SourceFirmware -Algorithm SHA256).Hash -ne $stockHash) {
    throw 'Select the original Nikon Z7 C 3.80 Z_7_0380.bin.'
}
if (-not $BuildDirectory) {
    $stamp = Get-Date -Format 'yyyyMMdd-HHmmss-fff'
    $BuildDirectory = Join-Path $PSScriptRoot ".private/builds/abi5-$stamp"
}
$BuildDirectory = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($BuildDirectory)
if (Test-Path -LiteralPath $BuildDirectory) { throw 'Choose a new BuildDirectory.' }

$buildOptions = @()
if ($LlvmBin) {
    $buildOptions += @('--llvm-bin', (Resolve-Path -LiteralPath $LlvmBin).Path)
} else {
    Get-Command clang.exe,ld.lld.exe -CommandType Application -ErrorAction Stop | Out-Null
}
if ($QemuCheckout) {
    $buildOptions += @('--with-qemu', (Resolve-Path -LiteralPath $QemuCheckout).Path)
    if ($QemuWorkDirectory) {
        $workDir = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($QemuWorkDirectory)
        $buildOptions += @('--qemu-work-dir', $workDir)
    }
    if ($QemuArchive) { $buildOptions += @('--qemu-archive', (Resolve-Path -LiteralPath $QemuArchive).Path) }
} elseif ($QemuWorkDirectory -or $QemuArchive) {
    throw 'QemuWorkDirectory and QemuArchive require QemuCheckout.'
}

Push-Location $PSScriptRoot
try {
    $venv = Join-Path $PSScriptRoot '.private/venv-windows'
    $python = Join-Path $venv 'Scripts/python.exe'
    $checkPython = 'import sys; sys.exit(sys.version_info < (3, 12) or sys.maxsize <= 2**32)'
    if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
        $pythonArgs = @()
        if ($PythonPath) {
            $bootstrap = $PythonPath
        } elseif ($launcher = Get-Command py.exe -ErrorAction SilentlyContinue) {
            $bootstrap = $launcher.Source
            $pythonArgs = @('-3')
        } else {
            $bootstrap = (Get-Command python.exe -CommandType Application).Source
        }
        Invoke-Checked $bootstrap ($pythonArgs + @('-c', $checkPython))
        Invoke-Checked $bootstrap ($pythonArgs + @('-m', 'venv', $venv))
    }
    Invoke-Checked $python @('-c', $checkPython)
    Invoke-Checked $python @('-m', 'pip', 'install', '.')

    Invoke-Checked $python (@('-m', 'z7_extensions', 'build', '--source', $SourceFirmware,
                              '--output', $BuildDirectory) + $buildOptions)
    $report = Get-Content -LiteralPath (Join-Path $BuildDirectory 'build.json') -Raw | ConvertFrom-Json
    if ($report.abi -ne 5) { throw "V2.1 requires ABI 5, got ABI $($report.abi)." }
    $hashes = @{
        'EG161080.BIN' = $report.sha256
        'loader.main.bin' = $report.main_payload_sha256
        'Z7APP.BIN' = $report.card_sha256
    }
    foreach ($name in $hashes.Keys) {
        $actual = (Get-FileHash -LiteralPath (Join-Path $BuildDirectory $name) -Algorithm SHA256).Hash
        if ($actual -ne $hashes[$name]) { throw "$name did not match build.json." }
    }
    Write-Host "Verified V2.1 (ABI 5) loader, MAIN image and card module in $BuildDirectory"
} finally {
    Pop-Location
}

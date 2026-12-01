#Requires -Version 7.0
[CmdletBinding()]
param(
    [string]$ConfigPath = "$PSScriptRoot\config.json",
    [string]$OutputDirectory = (Join-Path ([IO.Path]::GetTempPath()) ("dls-" + [guid]::NewGuid().ToString('N'))),
    [string]$VisualStudio
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
Import-Module "$PSScriptRoot\tools\Experiment.psm1" -Force
Import-Module "$PSScriptRoot\tools\DlsTools.psm1" -Force
$config = Read-DlsConfig $ConfigPath
$out = [IO.Path]::GetFullPath($OutputDirectory)
Assert-DlsSafePath $out
if (Test-Path -LiteralPath $out) { throw "Refusing to overwrite: $out" }
$null = New-Item -ItemType Directory -Path $out

$targets = if ($VisualStudio) {
    @{name=$VisualStudio; directory=$out}
} else {
    $vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
    $component = if ([Runtime.InteropServices.RuntimeInformation]::OSArchitecture -eq 'Arm64') {'ARM64'} else {'x86.x64'}
    @{name='Visual Studio 2022'; range='[17.0,18.0)'; directory="$out\vs2022"}
    @{name='Visual Studio 2026'; range='[18.0,19.0)'; directory="$out\vs2026"}
}
$table = @(
    '| MSVC toolchain | Original: median compile time | Cached-pointer version: median compile time | Original: median matrix fill | Cached-pointer version: median matrix fill |'
    '|---|---:|---:|---:|---:|'
)
$failed = $false
foreach ($target in $targets) {
    $name = $target.name
    try {
        $install = $VisualStudio
        if (!$install) {
            if (Test-Path -LiteralPath $vswhere -PathType Leaf) {
                $install = & $vswhere -latest -products '*' -prerelease -version $target.range -requires "Microsoft.VisualStudio.Component.VC.Tools.$component" -property installationPath
                if ($LASTEXITCODE -ne 0) { throw "vswhere exited with code $LASTEXITCODE" }
            }
            if (!$install) {
                $table += "| $name (skipped: native C++ tools not found) | - | - | - | - |"
                continue
            }
            $null = New-Item -ItemType Directory -Path $target.directory
        }
        Write-Host "Measuring $name | $install"
        $summary = & "$PSScriptRoot\tools\Measure-DlsToolchain.ps1" -VisualStudio $install -Config $config -ConfigPath $ConfigPath -OutputDirectory $target.directory
        $compile = $summary | Where-Object { $_.phase -eq 'compile' -and $_.metric -eq 'wall_s' }
        $fill = $summary | Where-Object { $_.phase -eq 'run' -and $_.metric -eq 'ns_per_fill' }
        $table += '| {0} | {1:F2} s | {2:F2} s | {3:F2} ns/fill | {4:F2} ns/fill |' -f $name,
            $compile.original.median,$compile.cached.median,$fill.original.median,$fill.cached.median
    } catch {
        $failed = $true
        Write-Warning "${name}: $($_.Exception.Message)"
        $table += "| $name (failed) | - | - | - | - |"
    }
}
$table | Set-Content -LiteralPath "$out\summary.txt" -Encoding utf8
Write-Host "Summary: $out\summary.txt"
$table | Write-Host
if ($failed) { throw 'One or more MSVC comparisons failed; see diagnostics above.' }

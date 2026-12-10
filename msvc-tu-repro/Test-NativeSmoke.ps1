#Requires -Version 7.2
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$OpenCvRepository,
    [Parameter(Mandatory)][string]$WorkDirectory,
    [ValidateSet('x64','arm64')][string]$ExpectedArchitecture
)
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop'
Import-Module (Join-Path $PSScriptRoot 'NativeToolchain.psm1')
$tools=Get-FixtureToolchain
$arch=$tools.Architecture
if ($ExpectedArchitecture -and $arch -ne $ExpectedArchitecture) { throw "Requested $ExpectedArchitecture smoke; running on $arch." }
foreach ($key in 'CL','_CL_','LINK','_LINK_') {
    if ([Environment]::GetEnvironmentVariable($key)) { throw "Unexpected toolchain override: $key." }
}
$repo=(Resolve-Path -LiteralPath $OpenCvRepository).Path
$work=$ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($WorkDirectory)
foreach ($root in $PSScriptRoot,$repo) {
    if ($work -ieq $root -or $work.StartsWith($root.TrimEnd('\')+'\',[StringComparison]::OrdinalIgnoreCase)) { throw 'Use a new local work directory outside the package and checkout.' }
}
if (Test-Path -LiteralPath $work) { throw 'WorkDirectory must be new.' }
$null=New-Item -ItemType Directory -Path $work
$flags=@('/nologo','/std:c++17','/MD','/O2','/Ob2','/Oi','/GR','/EHa','/fp:precise','/bigobj','/FS','/DNDEBUG')
if ($arch -eq 'arm64') { $flags+='/D_ARM64_DISTINCT_NEON_TYPES' }
$fixtures='unicode','unicode-maps','unicode-constant-backing','onnx','tflite','broadcast','resize-block'
$receipt=[ordered]@{status='incomplete';scope='functional smoke only; no timing';architecture=$arch
    compilerVersion=(Get-Item -LiteralPath $tools.Compiler).VersionInfo.FileVersion;cases=@()}
try {
    foreach ($case in $fixtures) {
        $inputDir=Join-Path $work "$case-input"
        $f=& (Join-Path $PSScriptRoot 'Prepare-Case.ps1') -Case $case -OpenCvRepository $repo -OutputDirectory $inputDir
        $manifest=Get-Content -Raw -LiteralPath $f.FullName|ConvertFrom-Json -AsHashtable
        foreach ($variant in 'A','B') {
            $src=Join-Path $inputDir $variant
            $dir=(New-Item -ItemType Directory -Path (Join-Path $work "$case-$variant")).FullName
            Push-Location -LiteralPath $dir
            try {
                & $tools.Compiler @flags (Join-Path $src 'case.cpp') (Join-Path $src 'check.cpp') '/Fe:check.exe' '/link' '/INCREMENTAL:NO' *> compile.log
                if ($LASTEXITCODE) { throw "Compilation failed for $case/$variant; see $dir\compile.log." }
                Assert-FixtureMachine (Join-Path $dir 'check.exe') $arch
                & .\check.exe .\actual.bin
                if ($LASTEXITCODE -ne 0 -or (Get-FileHash -LiteralPath '.\actual.bin').Hash -cne $manifest.files['expected.bin']) {
                    throw "Compiled output mismatch for $case/$variant."
                }
            } finally { Pop-Location }
        }
        $receipt.cases+=$case
        Write-Host "$($arch): $case A and B passed."
    }
    $receipt.status='complete'
} finally {
    $receipt|ConvertTo-Json|Set-Content -Encoding utf8 -LiteralPath (Join-Path $work 'smoke.json')
}

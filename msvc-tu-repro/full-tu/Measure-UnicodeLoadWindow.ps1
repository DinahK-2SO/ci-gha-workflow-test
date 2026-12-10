#Requires -Version 7.2
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$OpenCvRepository,
    [Parameter(Mandatory)][string]$StockObject,
    [Parameter(Mandatory)][string]$CandidateObject,
    [Parameter(Mandatory)][string]$WorkDirectory,
    [ValidateRange(4,1000)][int]$Blocks=96,
    [switch]$SmokeOnly,
    [switch]$CrtWindow
)
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop'
if ($SmokeOnly -and $CrtWindow) { throw 'SmokeOnly does not take performance measurements.' }
$package=Split-Path -Parent $PSScriptRoot
Import-Module (Join-Path $package NativeToolchain.psm1)
$tools=Get-FixtureToolchain
foreach ($key in 'CL','_CL_','LINK','_LINK_') {
    if ([Environment]::GetEnvironmentVariable($key)) { throw "Ambient override: $key" }
}
$src=(Resolve-Path -LiteralPath $OpenCvRepository).Path
$pin=git -C $src rev-parse --verify HEAD
if ($LASTEXITCODE -or @(git -C $src status --porcelain).Count) { throw 'Use a clean matching public-header checkout.' }
$work=$ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($WorkDirectory)
foreach ($dir in $src,$package) {
    if ($work -ieq $dir -or $work.StartsWith($dir.TrimEnd('\')+'\',[StringComparison]::OrdinalIgnoreCase)) { throw 'WorkDirectory must be outside the package and checkout.' }
}
if (Test-Path -LiteralPath $work) { throw 'Use a new private work directory.' }
$objects=@((Resolve-Path -LiteralPath $StockObject).Path,(Resolve-Path -LiteralPath $CandidateObject).Path)
foreach ($obj in $objects) { Assert-FixtureMachine $obj $tools.Architecture -Coff }
$null=New-Item -ItemType Directory -Path $work
$range=& (Join-Path $package Prepare-Case.ps1) -Case unicode -OpenCvRepository $src -OutputDirectory (Join-Path $work range-oracle)
$maps=& (Join-Path $package Prepare-Case.ps1) -Case unicode-maps -OpenCvRepository $src -OutputDirectory (Join-Path $work maps-oracle)
function Add-Word([uint32]$Digest,[uint32]$Word) {
    [uint32](((([uint64]$Digest -bxor [uint64]$Word)*[uint64]16777619)) -band [uint64]4294967295)
}
$hash=[uint32]2166136261
foreach ($manifest in $range,$maps) {
    $info=Get-Content -Raw -LiteralPath $manifest.FullName|ConvertFrom-Json
    $r=[IO.BinaryReader]::new([IO.File]::OpenRead((Join-Path $manifest.DirectoryName expected.bin)))
    try {
        $isRange=$info.case -eq 'unicode'
        $tables=if($isRange){1}else{2}
        for($t=0;$t -lt $tables;$t++){
            $count=if($isRange){[uint32]$info.units}else{$r.ReadUInt32()}
            $hash=Add-Word $hash $count
            for($i=0;$i -lt $count;$i++){
                $hash=Add-Word $hash ($r.ReadUInt32())
                $second=if($isRange){$r.ReadUInt16()}else{$r.ReadUInt32()}
                $hash=Add-Word $hash $second
            }
        }
    } finally { $r.Dispose() }
}
$meta=[ordered]@{status='incomplete';architecture=$tools.Architecture;headerCommit=$pin;smokeOnly=[bool]$SmokeOnly;crtWindow=[bool]$CrtWindow;expectedDigest=$hash
    compiler=(Get-Item $tools.Compiler).VersionInfo.FileVersion; stockSHA256=(Get-FileHash $objects[0]).Hash;candidateSHA256=(Get-FileHash $objects[1]).Hash}
Push-Location -LiteralPath $work
try {
    $flags=@('/nologo','/std:c++17','/MD','/O2','/EHsc')
    & $tools.Compiler @flags /c /Fodigest.obj ("/I"+(Join-Path $src 'modules\dnn\src\tokenizer')) (Join-Path $PSScriptRoot unicode-load-digest.cpp) *> digest.log
    if ($LASTEXITCODE) { throw "Digest compilation failed: $work\digest.log" }
    if ($CrtWindow) {
        & $tools.Compiler @flags /c /Focrt-window.obj (Join-Path $PSScriptRoot unicode-crt-window.cpp) *> crt-window.log
        if ($LASTEXITCODE) { throw "CRT marker compilation failed: $work\crt-window.log" }
    }
    foreach($i in 0,1){
        $name=@('stock','candidate')[$i]
        $null=New-Item -ItemType Directory -Path $name
        $extra=if ($CrtWindow) {@('crt-window.obj',"/map:$name\layout.map")} else {@()}
        & $tools.Linker /nologo /dll /incremental:no ("/out:$name\unicode-quality.dll") ("/implib:$name\digest.lib") digest.obj $objects[$i] @extra *> "$name\link.log"
        if ($LASTEXITCODE) { throw "Test DLL link failed: $work\$name\link.log" }
        Assert-FixtureMachine (Join-Path $work "$name\unicode-quality.dll") $tools.Architecture
        if ($CrtWindow) {
            $map=Get-Content -Raw -LiteralPath "$name\layout.map"
            $addr=@{}
            foreach ($group in 'XCL','XCU') {
                $cap=[regex]::Matches($map,'(?im)^\s*([\da-f]+):([\da-f]+)\s+([\da-f]+)H\s+\.CRT\$'+$group+'\s+DATA\b')
                if ($cap.Count -ne 1) { throw "No unique CRT $group segment in $name map." }
                $addr[$group]=@(foreach($g in 1,2,3){[Convert]::ToInt64($cap[0].Groups[$g].Value,16)})
            }
            if ($addr.XCL[0] -ne $addr.XCU[0] -or !$addr.XCL[2] -or !$addr.XCU[2] -or $addr.XCL[1]+$addr.XCL[2] -gt $addr.XCU[1]) { throw "Unverified startup marker ordering in $name." }
        }
    }
    $null=New-Item -ItemType Directory -Path repeat
    Copy-Item -LiteralPath 'stock\unicode-quality.dll' -Destination 'repeat\unicode-quality.dll'
    if ((Get-FileHash 'stock\unicode-quality.dll').Hash -cne (Get-FileHash 'repeat\unicode-quality.dll').Hash) { throw 'Unchanged DLL copy differs.' }
    & $tools.Compiler @flags (Join-Path $PSScriptRoot unicode-load-window.cpp) /Fe:window.exe /link /incremental:no *> host.log
    if ($LASTEXITCODE) { throw "Test host build failed: $work\host.log" }
    Assert-FixtureMachine (Join-Path $work window.exe) $tools.Architecture
    if ($SmokeOnly) { & .\window.exe --smoke $hash }
    else {
        $meta.blocks=$Blocks
        if ($CrtWindow) { & .\window.exe $Blocks $hash --crt-window > windows.csv }
        else { & .\window.exe $Blocks $hash > windows.csv }
    }
    if ($LASTEXITCODE) { throw "Load, digest, or unload failed (exit $LASTEXITCODE)." }
    $meta.status='complete'
} finally {
    Pop-Location
    $meta|ConvertTo-Json|Set-Content -Encoding utf8 -LiteralPath (Join-Path $work run.json)
}
if ($SmokeOnly) { Get-Item -LiteralPath (Join-Path $work run.json) }
else { Get-Item -LiteralPath (Join-Path $work windows.csv) }

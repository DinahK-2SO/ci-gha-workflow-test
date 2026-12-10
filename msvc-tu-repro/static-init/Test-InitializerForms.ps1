#Requires -Version 7.2
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$WorkDirectory,
    [ValidateRange(1,4096)][int[]]$RowCounts=@(1,32),
    [ValidateSet('x64','arm64')][string]$ExpectedArchitecture
)
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop'
Import-Module (Join-Path $PSScriptRoot '..\NativeToolchain.psm1')
$tools=Get-FixtureToolchain
if ($ExpectedArchitecture -and $ExpectedArchitecture -ne $tools.Architecture) { throw 'Unexpected native architecture.' }
foreach ($key in 'CL','_CL_','LINK','_LINK_') {
    if ([Environment]::GetEnvironmentVariable($key)) { throw "Ambient override: $key" }
}
$work=$ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($WorkDirectory)
$package=Split-Path -Parent $PSScriptRoot
if ((Test-Path -LiteralPath $work) -or $work -ieq $package -or $work.StartsWith($package+'\',[StringComparison]::OrdinalIgnoreCase)) { throw 'Use a new private work directory outside the package.' }
if (@($RowCounts|Sort-Object -Unique).Count -ne $RowCounts.Count) { throw 'Duplicate row count.' }
$null=New-Item -ItemType Directory -Path $work
function Get-StartupSlots([string]$path) {
    $r=[IO.BinaryReader]::new([IO.File]::OpenRead($path))
    try {
        $s=$r.BaseStream
        if ($r.ReadUInt16() -eq 0) {
            # Assert-FixtureMachine has already checked the bigobj signature.
            $s.Position=44; $sections=$r.ReadUInt32(); $table=56
        } else {
            $sections=$r.ReadUInt16(); $s.Position=16; $table=20+$r.ReadUInt16()
        }
        if ($table+40L*$sections -gt $s.Length) { throw 'Truncated COFF section table.' }
        $total=0
        for ($i=0;$i -lt $sections;$i++) {
            $entry=$table+40L*$i; $s.Position=$entry
            if ([Text.Encoding]::ASCII.GetString($r.ReadBytes(8)) -cne '.CRT$XCU') { continue }
            $s.Position=$entry+24; $rel=$r.ReadUInt32()
            $s.Position=$entry+32; $count=$r.ReadUInt16()
            if ($count -eq 0xffff -or ($count -and ($rel -eq 0 -or $rel+10L*$count -gt $s.Length))) { throw 'Invalid or extended startup relocation table.' }
            $total+=$count
        }
        $total
    } finally { $r.Dispose() }
}
$results=[Collections.Generic.List[object]]::new()
$cases=[ordered]@{
    'list'=@(); 'c-array'=@('/DPROBE_ARRAY'); 'std-array'=@('/DPROBE_STD_ARRAY')
    'aggregate-list'=@('/DPROBE_AGGREGATE'); 'list-first-call'=@('/DPROBE_CALL')
    'list-first-named'=@('/DPROBE_NAMED'); 'list-explicit-elements'=@('/DPROBE_EXPLICIT')
    'list-high-steps'=@('/constexpr:steps10000000'); 'list-required-backing'=@('/DPROBE_BACKING')
    'list-noopt'=@(); 'array-noopt'=@('/DPROBE_ARRAY'); 'aggregate-list-noopt'=@('/DPROBE_AGGREGATE')
    'list-required-backing-noopt'=@('/DPROBE_BACKING'); 'list-split-const'=@('/DPROBE_SPLIT_CONST')
    'list-cxx20'=@(); 'list-constinit-cxx20'=@('/DPROBE_CONSTINIT')
    'array-constinit-cxx20'=@('/DPROBE_ARRAY','/DPROBE_CONSTINIT')
    'array-runtime-constinit-cxx20'=@('/DPROBE_ARRAY','/DPROBE_CONSTINIT','/DPROBE_RUNTIME')
    'list-runtime'=@('/DPROBE_RUNTIME'); 'array-runtime'=@('/DPROBE_ARRAY','/DPROBE_RUNTIME')
}
$meta=[ordered]@{status='incomplete';architecture=$tools.Architecture;compiler=(Get-Item -LiteralPath $tools.Compiler).VersionInfo.FileVersion
    compilerSHA256=(Get-FileHash -LiteralPath $tools.Compiler).Hash;scope='COFF registration and linked values; no timing'}
try {
    foreach ($count in $RowCounts) {
        $inputs=(New-Item -ItemType Directory -Path (Join-Path $work $count)).FullName
        $lines=for ($i=0;$i -lt $count;$i++) {
            $v=[string](3*$i+1)
            if ($i -eq 0) { $v="FIRST($v)" } elseif ($i -eq $count-1) { $v="LAST($v)" }
            "ROW($v,$((17*$i+7) -band 65535))"
        }
        [IO.File]::WriteAllLines((Join-Path $inputs values.inc),[string[]]$lines,[Text.UTF8Encoding]::new($false))
        foreach ($name in $cases.Keys) {
            $dir=(New-Item -ItemType Directory -Path (Join-Path $inputs $name)).FullName
            $std=if ($name.EndsWith('-cxx20')) {'/std:c++20'} else {'/std:c++17'}
            $opt=if ($name.EndsWith('-noopt')) {@('/Od','/Ob0')} else {@('/O2','/Ob2')}
            $flags=@('/nologo',$std,'/MD','/EHa','/Gy','/bigobj',"/DPROBE_COUNT=$count","/I$inputs")+@($opt)+$cases[$name]
            Push-Location -LiteralPath $dir
            try {
                & $tools.Compiler @flags /c /Fotable.obj (Join-Path $PSScriptRoot table.cpp) *> producer.log
                if ($LASTEXITCODE) {
                    $errors=@(Get-Content -LiteralPath producer.log|Select-String '\b(C\d{4}):')
                    if ($name -notin 'list-constinit-cxx20','array-runtime-constinit-cxx20' -or
                        !$errors.Count -or @($errors|Where-Object {$_.Matches[0].Groups[1].Value -notin 'C2127','C2131'}).Count) { throw "Producer failed: $dir\producer.log" }
                    $results.Add([pscustomobject]@{rows=$count;form=$name;status='constant-initialization-rejected';diagnostic=$errors[0].Matches[0].Groups[1].Value})
                    continue
                }
                if ($name -eq 'array-runtime-constinit-cxx20') { throw 'Required initialization accepted a call to an external non-constexpr function.' }
                Assert-FixtureMachine (Join-Path $dir table.obj) $tools.Architecture -Coff
                & $tools.Compiler @flags /c /Foreader.obj (Join-Path $PSScriptRoot reader.cpp) *> reader.log
                if ($LASTEXITCODE) { throw "Reader failed: $dir\reader.log" }
                & $tools.Linker /nologo /incremental:no /out:check.exe reader.obj table.obj *> link.log
                if ($LASTEXITCODE) { throw "Link failed: $dir\link.log" }
                Assert-FixtureMachine (Join-Path $dir check.exe) $tools.Architecture
                & .\check.exe
                if ($LASTEXITCODE) { throw "Incorrect values, call order, or call count for $name/$count." }
                $slots=Get-StartupSlots (Join-Path $dir table.obj)
                $results.Add([pscustomobject]@{rows=$count;form=$name;status='linked';startupRelocations=$slots;objectSHA256=(Get-FileHash -LiteralPath table.obj).Hash;valuesAndCalls='passed'})
            } finally { Pop-Location }
        }
    }
    $meta.status='complete'
} finally {
    $meta.results=$results.ToArray()
    $meta|ConvertTo-Json -Depth 4|Set-Content -Encoding utf8 -LiteralPath (Join-Path $work forms.json)
}
Write-Host "Native $($tools.Architecture) initializer controls completed; constant-expression rejections are recorded separately."

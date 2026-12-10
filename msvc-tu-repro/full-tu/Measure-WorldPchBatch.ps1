#Requires -Version 7.2
<#
.SYNOPSIS
Compares a native CMake-generated world PCH with compiling identical real C++ inputs without it.
.DESCRIPTION
The two arms use the same pinned checkout and generated MSBuild project. The
PCH arm pays for a fresh PCH once per batch. Only compiler-process time is
measured, not the entire build. Outputs and command logs stay in approved storage.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$SourceDirectory,
    [Parameter(Mandatory)][string]$BuildDirectory,
    [Parameter(Mandatory)][string]$ExpectedCommit,
    [Parameter(Mandatory)][string]$ResultsDirectory,
    [switch]$SmokeOnly
)
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop'
Import-Module (Join-Path $PSScriptRoot '..\NativeToolchain.psm1')
$tools=Get-FixtureToolchain
$arch=$tools.Architecture
foreach ($key in 'CL','_CL_') { if ([Environment]::GetEnvironmentVariable($key)) { throw "Ambient override: $key." } }
$cl=$tools.Compiler
$src=(Resolve-Path -LiteralPath $SourceDirectory).Path
$build=(Resolve-Path -LiteralPath $BuildDirectory).Path
$platform=@(Select-String -LiteralPath (Join-Path $build 'CMakeCache.txt') -Pattern '^CMAKE_GENERATOR_PLATFORM:[^=]*=([^,]+)(?:,.*)?$')
if ($platform.Count -ne 1 -or $platform[0].Matches[0].Groups[1].Value -ne $arch) { throw "Expected a native $arch Visual Studio build cache." }
$out=$ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($ResultsDirectory)
if ($ExpectedCommit -notmatch '^[0-9a-f]{40}$' -or (git -C $src rev-parse HEAD) -cne $ExpectedCommit -or @(git -C $src status --porcelain).Count) { throw 'Expected a clean checkout at the exact candidate pin.' }
foreach ($root in $src,$build,$PSScriptRoot) {
    if ($out -ieq $root -or $out.StartsWith($root.TrimEnd('\')+'\',[StringComparison]::OrdinalIgnoreCase)) { throw 'Use an output directory outside inputs.' }
}
if (Test-Path -LiteralPath $out) { throw 'ResultsDirectory must be new.' }
$dir=Join-Path $build 'modules\world'
$log=@(Get-ChildItem (Join-Path $dir 'opencv_world.dir\Release') -File -Recurse -Filter 'CL.command.1.tlog')
if ($log.Count -ne 1) { throw 'Missing or ambiguous native world tracking file.' }
$records=@(Get-Content -Encoding unicode -LiteralPath $log[0].FullName)
$units='modules/core/src/alloc.cpp','modules/imgproc/src/templmatch.cpp','modules/features/src/blobdetector.cpp',
       'modules/dnn/src/layers/rnn2_layer.cpp','modules/dnn/src/layers/tile2_layer.cpp','modules/core/src/utils/datafile.cpp',
       'modules/photo/src/denoising.cpp','modules/stitching/src/stitcher.cpp'
$indices=@{}
for ($i=0;$i -lt $records.Count;$i++) {
    if ($records[$i].StartsWith('^')) {
        $p=$records[$i].Substring(1)
        if ($indices.ContainsKey($p) -or $i+1 -ge $records.Count -or $records[$i+1].StartsWith('^')) { throw 'Ambiguous tracking record.' }
        $indices[$p]=$i+1
    }
}
$helper=@($indices.Keys|Where-Object {$_ -match '(?i)[\\/]cmake_pch\.cxx$'})
if ($helper.Count -ne 1) { throw 'No unique generated C++ PCH helper.' }
foreach ($u in $units) { if (!$indices.ContainsKey([IO.Path]::GetFullPath((Join-Path $src $u)))) { throw "Missing native command for $u." } }
$switches=@{}
foreach ($k in 'Fo','Fd','Fp','FI','Yc','Yu') { $switches[$k]='(?i)(?<!\S)[/-]'+$k+'(?!:)(?:"[^"]+"|[^\s"]+)' }
function Get-TrialCommand($key,$arm,$obj,$pch,$create) {
    $args=$records[$indices[$key]]
    if ($args -notmatch '(?i)(?:^|\s)[/-]O2(?:\s|$)' -or !$args.Contains($key,[StringComparison]::OrdinalIgnoreCase)) { throw "Unexpected source command: $key." }
    foreach ($s in 'Fo','Fp',$(if($create){'Yc'}else{'Yu'}),'FI') {
        if ([regex]::Matches($args,$switches[$s]).Count -ne 1) { throw "Expected one /$s in command: $key." }
    }
    $forced=[regex]::Match($args,$switches.FI).Value.Substring(3).Trim('"')
    if ([IO.Path]::GetFileName($forced) -ine 'cmake_pch.hxx') { throw 'Will not remove a product forced include.' }
    $args=[regex]::Replace($args,$switches.Fo,{param($m) '/Fo"'+$obj+'"'})
    $args=[regex]::Replace($args,$switches.Fd,{param($m) '/Fd"'+[IO.Path]::ChangeExtension($obj,'.pdb')+'"'})
    $args=[regex]::Replace($args,'(?i)(?<!\S)[/-]MP\d*(?=\s|$)','')
    if ($arm -eq 'A') {
        foreach ($s in 'Yu','Fp','FI') { $args=[regex]::Replace($args,$switches[$s],'') }
    } else { $args=[regex]::Replace($args,$switches.Fp,{param($m) '/Fp"'+$pch+'"'}) }
    $args
}
function Compile($key,$arm,$id,$batch,$pch,$create) {
    $trial=Join-Path $batch $id;$null=New-Item -ItemType Directory -Path $trial
    $obj=Join-Path $trial 'unit.obj';$rsp=Join-Path $trial 'compile.rsp'
    [IO.File]::WriteAllText($rsp,(Get-TrialCommand $key $arm $obj $pch $create),[Text.UnicodeEncoding]::new($false,$true))
    $pi=[Diagnostics.ProcessStartInfo]::new($cl);$pi.UseShellExecute=$false;$pi.WorkingDirectory=$dir
    $pi.RedirectStandardOutput=$true;$pi.RedirectStandardError=$true;$pi.ArgumentList.Add('@'+$rsp)
    $p=[Diagnostics.Process]::new();$p.StartInfo=$pi
    try {
        if (!$SmokeOnly) { $clock=[Diagnostics.Stopwatch]::StartNew() }
        if (!$p.Start()) { throw "Could not start $cl." }
        $stdout=$p.StandardOutput.ReadToEndAsync();$stderr=$p.StandardError.ReadToEndAsync();$p.WaitForExit()
        if (!$SmokeOnly) { $clock.Stop() }
        $msg=$stdout.GetAwaiter().GetResult()+$stderr.GetAwaiter().GetResult()
        [IO.File]::WriteAllText((Join-Path $trial 'compiler.log'),$msg)
        if ($p.ExitCode -ne 0 -or !(Test-Path -LiteralPath $obj -PathType Leaf) -or $msg -match '(?i)(warning C460[25]|warning C465[123]|warning C4599|warning D9002)') {
            throw "Failed or inconsistent compilation; see $trial."
        }
        Assert-FixtureMachine $obj $arch -Coff
        if (!$SmokeOnly) { return $clock.Elapsed.TotalMilliseconds }
    } finally { $p.Dispose() }
}
$null=New-Item -ItemType Directory -Path $out
$rows=[Collections.Generic.List[object]]::new()
$meta=[ordered]@{status='incomplete';pin=$ExpectedCommit;arch=$arch;toolset=$env:VCToolsVersion;compilerSHA256=(Get-FileHash $cl).Hash
    commandsSHA256=(Get-FileHash $log[0].FullName).Hash;units=$units;scope='sum of serial native compiler-process intervals, fresh PCH construction included in B'}
if ($SmokeOnly) { $meta.scope='native COFF/PCH smoke only; no timing' }
try {
    $sequence=if ($SmokeOnly) {'A','B'} else {'A','B','A','B','A','A','B','A'}
    for ($i=0;$i -lt $sequence.Count;$i++) {
        if (!$SmokeOnly -and (Get-Process -Name cl,clang-cl,msbuild,link,ninja -ErrorAction SilentlyContinue)) { throw 'Competing build processes; do not time this batch.' }
        $arm=$sequence[$i];$batch=Join-Path $out "$i-$arm";$null=New-Item -ItemType Directory -Path $batch
        $pch=Join-Path $batch 'world.pch'
        $prep=if ($arm -eq 'B') { Compile $helper[0] $arm 'pch' $batch $pch $true } else { 0.0 }
        if ($arm -eq 'B' -and !(Test-Path -LiteralPath $pch -PathType Leaf)) { throw 'The PCH was not created in the measured batch.' }
        $total=$prep
        for ($j=0;$j -lt $units.Count;$j++) {
            $ms=Compile ([IO.Path]::GetFullPath((Join-Path $src $units[$j]))) $arm $j $batch $pch $false
            if (!$SmokeOnly) { $total+=$ms }
        }
        if (!$SmokeOnly) { $rows.Add([pscustomobject]@{trial=$i;warmup=($i -lt 2);arm=$arm;unitCount=$units.Count;pchMs=$prep;compilerWallMs=$total}) }
        else { Write-Host "$($arch): $arm compiled all $($units.Count) native product objects." }
    }
    if (!$SmokeOnly) { $rows|Export-Csv -Encoding utf8 -LiteralPath (Join-Path $out 'trials.csv') }
    $meta.status='complete'
} finally {
    if (!$SmokeOnly) { $meta.passed=$rows.Count }
    $meta|ConvertTo-Json -Depth 4|Set-Content -Encoding utf8 -LiteralPath (Join-Path $out 'run.json')
}

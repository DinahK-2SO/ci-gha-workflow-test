#Requires -Version 7.2
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$BuildDirectory,
    [Parameter(Mandatory)][string]$OutputDirectory,
    [Parameter(Mandatory)][string]$MSBuild,
    [Parameter(Mandatory)][string]$Python,
    [ValidateSet('x64','ARM64')][string]$Architecture='x64',
    [ValidateSet('off','shared1','shared4')][string]$Mode='off',
    [switch]$TestMissingObject
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
if ([Runtime.InteropServices.RuntimeInformation]::OSArchitecture.ToString() -ine $Architecture) { throw 'Use the native OS architecture' }
foreach ($var in 'CL','_CL_') { if ([Environment]::GetEnvironmentVariable($var)) { throw "Unset ambient compiler override $var" } }
$build=(Resolve-Path -LiteralPath $BuildDirectory).Path
$out=$ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputDirectory)
if (Test-Path -LiteralPath $out) { throw 'OutputDirectory must be new.' }
if ($out.StartsWith($build+'\',[StringComparison]::OrdinalIgnoreCase) -or $out -ieq $build) { throw 'Keep evidence outside the disposable build tree.' }
$cache=Get-Content -LiteralPath (Join-Path $build 'CMakeCache.txt')
$homeRow=@($cache | Where-Object { $_ -like 'CMAKE_HOME_DIRECTORY:INTERNAL=*' })
if ($homeRow.Count -ne 1 -or "CMAKE_GENERATOR_PLATFORM:INTERNAL=$Architecture" -notin $cache) { throw 'Unexpected CMake VS source/platform.' }
$src=(Resolve-Path -LiteralPath ($homeRow[0] -split '=',2)[1]).Path
if ($out -ieq $src -or $out.StartsWith($src+'\',[StringComparison]::OrdinalIgnoreCase)) { throw 'Keep evidence outside the source tree.' }
if ((git -C $src rev-parse HEAD) -cne '8b5e51541d6ae89aa8a122558d86cec67301eeca' -or @(git -C $src status --porcelain --untracked-files=no).Count) { throw 'Use the clean pinned checkout.' }
$project=(Get-Item (Join-Path $build 'modules\world\opencv_world.vcxproj')).FullName
$expected=@(Get-Content -LiteralPath (Join-Path $PSScriptRoot 'inputs.txt'))
$paths=@($expected | ForEach-Object { (Get-Item (Join-Path $src $_)).FullName })
New-Item $out -ItemType Directory | Out-Null
$selection=Join-Path $out 'selection.txt'; $paths | Set-Content -LiteralPath $selection
$items=Join-Path $out 'items.txt';$log=Join-Path $out 'native.log'
$baseArgs=@('/nologo','/nr:false','/p:Configuration=Release',"/p:Platform=$Architecture",'/p:BuildProjectReferences=false')
& $MSBuild $project /t:Clean /m:1 /v:quiet @baseArgs *> (Join-Path $out 'clean.log')
if ($LASTEXITCODE) { throw 'Cleaning the disposable world project failed' }
$int=Join-Path (Split-Path $project) 'opencv_world.dir\Release'
if ((Test-Path $int) -and @(Get-ChildItem -LiteralPath $int -File -Recurse -Filter '*.obj').Count) { throw 'Clean left native objects.' }
$opts=@($project,'/m:4','/v:normal','/t:CustomBuild;_ClCompile')+$baseArgs+@(
    "/p:CustomAfterMicrosoftCommonTargets=$(Join-Path $PSScriptRoot 'SelectInputs.targets')",
    "/p:ProbeSelection=$selection","/p:ProbeItems=$items")
if ($Mode -ne 'off') {
    $jobs=if ($Mode -eq 'shared1') {1} else {4}
    $opts+=@('/p:MultiProcCL=true',"/p:MultiProcMaxCount=$jobs",'/p:EnforceProcessCountAcrossBuilds=true','/p:EnableClServerMode=true')
}
& $MSBuild @opts *> $log
if ($LASTEXITCODE) { throw "Native build failed: $log" }
$objects=@(Get-ChildItem -LiteralPath $int -File -Recurse -Filter '*.obj')
if ($objects.Count -ne $paths.Count) { throw "Expected $($paths.Count) new objects, got $($objects.Count)" }
& $Python -B (Join-Path $PSScriptRoot 'analyze_phases.py') $log (Join-Path $PSScriptRoot 'inputs.txt') ([Diagnostics.Stopwatch]::Frequency) (Join-Path $out 'phases.json')
if ($LASTEXITCODE) { throw 'Compiler clocks did not reconcile' }
$track=@(Get-ChildItem -LiteralPath $int -File -Recurse -Filter 'CL.command.*.tlog')
if (!$track.Count) { throw 'No native compiler command tracking' }
foreach ($t in $track) { Copy-Item -LiteralPath $t.FullName -Destination (Join-Path $out $t.Name) }
& $Python -B (Join-Path $PSScriptRoot 'verify_objects.py') $project $src (Join-Path $PSScriptRoot 'inputs.txt') $out $Architecture
if ($LASTEXITCODE) { throw 'Per-source /Fo, macro or COFF verification failed.' }
$receipt=[ordered]@{mode=$Mode;architecture=$Architecture;source=(git -C $src rev-parse HEAD);msbuild=(Get-Item $MSBuild).VersionInfo.ProductVersion;
    objects=@($objects | ForEach-Object {[ordered]@{name=[IO.Path]::GetRelativePath($int,$_.FullName);bytes=$_.Length;sha256=(Get-FileHash -LiteralPath $_.FullName).Hash}})
}
$receipt | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $out 'build.json')
if ($TestMissingObject) {
    $result=Get-Content -LiteralPath (Join-Path $out 'outputs.json') -Raw | ConvertFrom-Json -AsHashtable
    $key='modules/core/src/parallel/parallel.cpp'
    $victim=[IO.Path]::GetFullPath((Join-Path $int $result[$key].object))
    if (!(Test-Path -LiteralPath $victim -PathType Leaf) -or $victim -notin $objects.FullName -or (Get-Item -LiteralPath $victim).LinkType) {
        throw 'Missing-object test must target a regular object from this invocation.'
    }
    $repair=(New-Item (Join-Path $out 'repair') -ItemType Directory).FullName
    Remove-Item -LiteralPath $victim
    & $MSBuild @opts *> (Join-Path $repair 'native.log')
    if ($LASTEXITCODE) { throw 'Missing-object repair failed.' }
    & $Python -B (Join-Path $PSScriptRoot 'analyze_phases.py') (Join-Path $repair 'native.log') (Join-Path $PSScriptRoot 'inputs.txt') ([Diagnostics.Stopwatch]::Frequency) (Join-Path $repair 'phases.json') --only $key
    if ($LASTEXITCODE) { throw 'Missing-object repair did not compile exactly the removed source.' }
    foreach ($t in Get-ChildItem -LiteralPath $int -File -Recurse -Filter 'CL.command.*.tlog') { Copy-Item -LiteralPath $t.FullName -Destination (Join-Path $repair $t.Name) }
    & $Python -B (Join-Path $PSScriptRoot 'verify_objects.py') $project $src (Join-Path $PSScriptRoot 'inputs.txt') $repair $Architecture
    if ($LASTEXITCODE) { throw 'Repaired source/object mapping changed.' }
    if ((Get-FileHash (Join-Path $out 'outputs.json')).Hash -cne (Get-FileHash (Join-Path $repair 'outputs.json')).Hash) { throw 'Repaired object or compiler command differs.' }
    foreach ($obj in $objects) {
        if ($obj.FullName -ieq $victim) { continue }
        $relative=[IO.Path]::GetRelativePath($int,$obj.FullName)
        $before=@($receipt.objects | Where-Object name -eq $relative)[0]
        if ((Get-FileHash -LiteralPath $obj.FullName).Hash -cne $before.sha256) { throw "Unexpected rewrite of $relative" }
    }
}
$ph=Get-Content -Raw (Join-Path $out 'phases.json') | ConvertFrom-Json
"$Mode : $($objects.Count) objects, peak simultaneous source phases $($ph.peak_simultaneous_source_phases), overlap $($ph.at_least_two_active_ms) ms"

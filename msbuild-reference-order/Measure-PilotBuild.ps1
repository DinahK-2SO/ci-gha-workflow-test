#Requires -Version 7.2
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$BuildDirectory,
    [Parameter(Mandatory)][string]$OutputDirectory,
    [Parameter(Mandatory)][string]$MSBuild,
    [Parameter(Mandatory)][string]$CMake,
    [Parameter(Mandatory)][ValidateRange(1,64)][int]$Jobs,
    [switch]$Diagnostic,
    [ValidateSet('Off','On')][string]$WorldPch
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$build = (Resolve-Path -LiteralPath $BuildDirectory).Path
$out = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputDirectory)
if (Test-Path -LiteralPath $out) { throw 'OutputDirectory must be fresh' }
if ($out.Contains(';') -or $out.Contains(',')) { throw 'Do not use a comma or semicolon in the logger directory.' }
$all = (Get-Item (Join-Path $build 'ALL_BUILD.vcxproj')).FullName
$zero = (Get-Item (Join-Path $build 'ZERO_CHECK.vcxproj')).FullName
$cfg = @('/nologo','/nr:false','/v:quiet','/p:Configuration=Release','/p:Platform=x64')
$tune = @('/p:MultiProcCL=true',"/p:MultiProcMaxCount=$Jobs",'/p:EnforceProcessCountAcrossBuilds=true','/p:EnableClServerMode=true')
New-Item $out -ItemType Directory | Out-Null
function Exec([string]$tool, [string[]]$argv, [string]$receipt) {
    $log = Join-Path $out $receipt
    & $tool @argv *> $log
    if ($LASTEXITCODE) { throw "$tool exited $LASTEXITCODE; see $log" }
}
$extra = @()
if ($Diagnostic) {
    $dll = Join-Path $out 'ReferenceLogger.dll'
    $fw = Join-Path (Split-Path (Resolve-Path -LiteralPath $MSBuild).Path) 'Microsoft.Build.Framework.dll'
    Exec (Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe') @('/nologo','/target:library',"/out:$dll","/reference:$fw",(Join-Path $PSScriptRoot 'ReferenceLogger.cs')) 'logger.log'
    $extra = @("/logger:ReferenceLogger,$dll;$(Join-Path $out 'events.tsv')")
}
Exec $MSBuild (@($all,'/t:Clean',"/m:$Jobs") + $cfg + $tune) 'clean.log'
$worldDir = Join-Path $build 'modules\world'
if ($WorldPch -and @(Get-ChildItem -LiteralPath $worldDir -Recurse -File -Filter '*.pch' | Where-Object { $_.FullName -match '[\\/]Release[\\/]' }).Count) {
    throw 'Clean left a world Release PCH. Reject the trial instead of timing a reused PCH.'
}
$left = @(Get-ChildItem (Join-Path $build 'modules\world'),(Join-Path $build 'samples') -Recurse -Filter *.obj |
    Where-Object { $_.FullName -match '[\\/]Release[\\/]' })
if ($left.Count) { throw "Clean left $($left.Count) Release object(s), first: $($left[0].FullName)" }
$sw = [Diagnostics.Stopwatch]::StartNew()
Exec $MSBuild (@($zero,'/m:1') + $cfg) 'stamp.log'
Exec $MSBuild (@($all,"/m:$Jobs") + $cfg + $tune + $extra) 'build.log'
$sw.Stop()
if ($WorldPch) {
    $files = @(Get-ChildItem -LiteralPath $worldDir -Recurse -File -Filter '*.pch' | Where-Object { $_.FullName -match '[\\/]Release[\\/]' })
    $tlogs = @(Get-ChildItem -LiteralPath (Join-Path $worldDir 'opencv_world.dir\Release') -Recurse -File -Filter 'CL.command.*.tlog')
    if (!$tlogs.Count) { throw 'No tracked world compiler commands' }
    $commands = @($tlogs | ForEach-Object { Get-Content -LiteralPath $_.FullName } | Where-Object { $_ -notmatch '^\^' })
    $create = @($commands | Where-Object { $_ -match '(?i)(?:^|\s)[-/]Yc' }).Count
    $use = @($commands | Where-Object { $_ -match '(?i)(?:^|\s)[-/]Yu' }).Count
    if (($WorldPch -eq 'On' -and ($files.Count -ne 1 -or $files[0].Length -le 0 -or !$create -or !$use)) -or
        ($WorldPch -eq 'Off' -and ($files.Count -or $create -or $use))) { throw "Unexpected PCH state: $WorldPch, files=$($files.Count), create=$create, use=$use" }
}
$prefix = Join-Path $out 'install'
Exec $CMake @('--install',$build,'--config','Release','--prefix',$prefix) 'install.log'
$world = @(Get-ChildItem -LiteralPath $prefix -Recurse -File -Filter 'opencv_world*.dll')
if ($world.Count -ne 1) { throw "Expected one installed world DLL; found $($world.Count)." }
$expected = @(Get-ChildItem -LiteralPath $build -Recurse -File -Filter 'example_*.vcxproj' |
    Where-Object BaseName -notlike '*_pilot_obj' | ForEach-Object BaseName | Sort-Object)
$built = @(Get-ChildItem (Join-Path $build 'bin\Release') -File -Filter 'example_*.exe' | ForEach-Object BaseName | Sort-Object)
if (!$expected.Count -or ($built -join "`n") -cne ($expected -join "`n")) { throw 'Built sample EXEs differ from generated sample inventory.' }
# The two multi-source pose tutorials have add_executable but no install rule at the pin.
$shipped = @($expected | Where-Object { $_ -notin 'example_tutorial_pnp_registration','example_tutorial_pnp_detection' })
$installed = @(Get-ChildItem -LiteralPath $prefix -Recurse -File -Filter 'example_*.exe')
$actual = @($installed | ForEach-Object BaseName | Sort-Object)
if (($shipped -join "`n") -cne ($actual -join "`n")) { throw "Installed sample inventory differs; expected $($shipped.Count), got $($actual.Count)." }
$version = @(Get-ChildItem -LiteralPath $prefix -Recurse -File -Filter 'opencv_version.exe')
if ($version.Count -ne 1) { throw 'Expected one installed version utility.' }
$old = $env:PATH
try {
    $env:PATH = "$($world[0].Directory.FullName);$old"
    $v = & $version[0].FullName
    if ($LASTEXITCODE -ne 0 -or $v -ne '5.2.0-dev') { throw "Unexpected installed version: $v" }
    foreach ($case in 'detect_mser','detect_blob') {
        $app = @($installed | Where-Object BaseName -eq "example_cpp_$case")
        if ($app.Count -ne 1) { throw "Missing installed $case" }
        $help = & $app[0].FullName '--help'
        if ($LASTEXITCODE -ne 0 -or ($help -join ' ') -notmatch 'Usage:') { throw "Installed $case failed its noninteractive help check." }
    }
} finally { $env:PATH = $old }
$report = [ordered]@{diagnostic=[bool]$Diagnostic; seconds=$sw.Elapsed.TotalSeconds; jobs=$Jobs; builtSamples=$built.Count; installedSamples=$installed.Count; version=$v}
if ($WorldPch) {
    $report.worldPch = [ordered]@{ mode=$WorldPch; bytes=$(if ($files.Count) {$files[0].Length} else {0}); createCommandRows=$create; useCommandRows=$use }
}
if ($Diagnostic) {
    $ev = Import-Csv -LiteralPath (Join-Path $out 'events.tsv') -Delimiter "`t"
    $worldEnd = @($ev | Where-Object { $_.Project -eq 'opencv_world' -and $_.Event -eq 'task-end' -and $_.Name -eq 'Link' })
    if ($worldEnd.Count -ne 1) { throw 'Expected one native world link end' }
    $start = ($ev | Measure-Object -Minimum Ticks).Minimum
    $report.worldLinkEndFromFirstEventS = ([long]$worldEnd[0].Ticks - [long]$start)/1e7
    $report.samples = foreach ($case in 'detect_mser','detect_blob') {
        $name = "example_cpp_$case"
        $compile = @($ev | Where-Object { $_.Project -in $name,"${name}_pilot_obj" -and $_.Event -eq 'task-end' -and $_.Name -in 'MultiToolTask','CL' })
        $link = @($ev | Where-Object { $_.Project -eq $name -and $_.Event -eq 'task-start' -and $_.Name -eq 'Link' })
        if (!$compile.Count -or $link.Count -ne 1) { throw "Missing $name compile/link evidence" }
        $last = [long](($compile | ForEach-Object {[long]$_.Ticks} | Sort-Object)[-1])
        [pscustomobject]@{name=$name; compileEndMinusWorldLinkEndS=($last-[long]$worldEnd[0].Ticks)/1e7; linkStartMinusWorldLinkEndS=([long]$link[0].Ticks-[long]$worldEnd[0].Ticks)/1e7}
    }
}
$report | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $out 'receipt.json')
$report | ConvertTo-Json -Depth 4

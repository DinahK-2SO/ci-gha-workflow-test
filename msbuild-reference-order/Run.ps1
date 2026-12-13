#Requires -Version 7.2
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$OutputDirectory,
    [Parameter(Mandatory)][string]$VSRoot,
    [string]$CMake = 'cmake',
    [string]$Generator = 'Visual Studio 17 2022',
    [ValidateSet('x64','ARM64')][string]$Architecture = 'x64'
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
function Invoke-Checked([string]$Program, [string[]]$Arguments) {
    & $Program @Arguments | Out-Host
    if ($LASTEXITCODE -ne 0) { throw "$Program exited with $LASTEXITCODE" }
}
$VSRoot = (Resolve-Path -LiteralPath $VSRoot).Path
$out = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputDirectory)
if (Test-Path -LiteralPath $out) { throw "Choose a fresh output directory: $out" }
if ($out.Contains(';') -or $out.Contains(',')) { throw 'MSBuild logger paths cannot contain comma or semicolon here.' }
$hostBin = if ([Runtime.InteropServices.RuntimeInformation]::OSArchitecture -eq 'Arm64') { 'arm64' } else { 'amd64' }
$bin = Join-Path $VSRoot "MSBuild\Current\Bin\$hostBin"
$engine = (Get-Item -LiteralPath (Join-Path $bin 'MSBuild.exe')).FullName
$csc = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
New-Item $out -ItemType Directory | Out-Null
$logger = Join-Path $out 'ReferenceLogger.dll'
Invoke-Checked $csc @('/nologo','/target:library',"/out:$logger","/reference:$(Join-Path $bin 'Microsoft.Build.Framework.dll')",(Join-Path $PSScriptRoot 'ReferenceLogger.cs'))

function EventTick($Events, $Project, $Kind, [string[]]$Names, [bool]$Last) {
    $rows = @($Events | Where-Object { $_.Project -eq $Project -and $_.Event -eq $Kind -and $_.Name -in $Names })
    if (!$rows.Count) { throw "Missing $Project $Kind $Names" }
    $values = @($rows | ForEach-Object { [long]$_.Ticks } | Sort-Object)
    if ($Last) { return $values[-1] }
    return $values[0]
}

$summary = foreach ($arm in 'stock','pass-option','split-object') {
    $build = Join-Path $out $arm
    $split = if ($arm -eq 'split-object') { 'ON' } else { 'OFF' }
    Invoke-Checked $CMake @('-S',$PSScriptRoot,'-B',$build,'-G',$Generator,'-A',$Architecture,
        "-DCMAKE_GENERATOR_INSTANCE=$VSRoot","-DSPLIT_OBJECT=$split")
    $eventsFile = Join-Path $build 'events.tsv'
    $opts = @((Join-Path $build 'ALL_BUILD.vcxproj'),'/nologo','/m:4','/nr:false','/v:quiet',
        '/p:Configuration=Release',"/p:Platform=$Architecture",'/p:MultiProcCL=true',
        '/p:MultiProcMaxCount=4','/p:EnforceProcessCountAcrossBuilds=true','/p:EnableClServerMode=true',
        "/logger:ReferenceLogger,$logger;$eventsFile","/bl:$(Join-Path $build 'native.binlog');ProjectImports=None")
    if ($arm -eq 'pass-option') { $opts += '/p:AllowParallelCompileInReferencedProjects=true' }
    Invoke-Checked $engine $opts
    $value = & (Join-Path $build 'Release\consumer.exe')
    if ($LASTEXITCODE -ne 0 -or $value -ne '52') { throw "Incorrect consumer output in $arm" }
    $events = Import-Csv -LiteralPath $eventsFile -Delimiter "`t"
    $who = if ($split -eq 'ON') { 'consumer_objects' } else { 'consumer' }
    $start = EventTick $events $who 'task-start' @('MultiToolTask','CL') $false
    $end = EventTick $events $who 'task-end' @('MultiToolTask','CL') $true
    $dllEnd = EventTick $events producer 'task-end' Link $true
    $linkStart = EventTick $events consumer 'task-start' Link $false
    $generated = EventTick $events generate_api 'task-end' CustomBuild $true
    $referenceStart = EventTick $events $who 'reference-start' ResolveProjectReferences $false
    $referenceEnd = EventTick $events $who 'reference-end' ResolveProjectReferences $true
    if ($end -lt $start -or $start -lt $generated -or $referenceEnd -lt $referenceStart) {
        throw "Invalid event order or consumer compile ahead of generated API in $arm"
    }
    if ($linkStart -lt $dllEnd) { throw "Consumer link started before producer link finished in $arm" }
    [pscustomobject]@{
        arm = $arm; compilerProject = $who; value = $value
        referenceStartMinusDllLinkEndMs = ($referenceStart - $dllEnd) / 10000.0
        referenceEndMinusDllLinkEndMs = ($referenceEnd - $dllEnd) / 10000.0
        compileStartMinusGeneratedHeaderMs = ($start - $generated) / 10000.0
        compileStartMinusDllLinkEndMs = ($start - $dllEnd) / 10000.0
        compileEndMinusDllLinkEndMs = ($end - $dllEnd) / 10000.0
        consumerLinkStartMinusDllLinkEndMs = ($linkStart - $dllEnd) / 10000.0
    }
}
$summary | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $out 'summary.json')
$summary

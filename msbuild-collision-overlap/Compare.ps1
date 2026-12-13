#Requires -Version 7.2
[CmdletBinding()]
param([Parameter(Mandatory)][string[]]$Runs)
$ErrorActionPreference='Stop'
Set-StrictMode -Version Latest
$reference=$null
$rows=foreach ($dir in $Runs) {
    $out=(Resolve-Path -LiteralPath $dir).Path
    $build=Get-Content -LiteralPath (Join-Path $out 'build.json') -Raw | ConvertFrom-Json
    $ph=Get-Content -LiteralPath (Join-Path $out 'phases.json') -Raw | ConvertFrom-Json
    $hash=(Get-FileHash -LiteralPath (Join-Path $out 'outputs.json')).Hash
    if (!$reference) { $reference=$hash }
    if ($hash -cne $reference) { throw "Tracked command, selected macro, output name or timestamp-neutral payload differs in $out" }
    $pairs=@($ph.overlapping_pairs | Where-Object same_stem)
    [pscustomobject]@{mode=$build.mode; peak=$ph.peak_simultaneous_source_phases; overlapMs=$ph.at_least_two_active_ms;
        overlappingSameStemPairs=$pairs.Count; outputsSHA256=$hash}
}
foreach ($mode in 'off','shared1','shared4') { if ($mode -notin $rows.mode) { throw "Missing $mode control" } }
$rows
foreach ($row in $rows) {
    if ($row.mode -eq 'shared4') {
        if ($row.peak -notin 2,3,4 -or !$row.overlappingSameStemPairs) { throw 'Four-slot same-stem overlap was not demonstrated within the budget.' }
    } elseif ($row.peak -ne 1 -or $row.overlapMs -ne 0) { throw "Serial control $($row.mode) was not serial on the selected inputs." }
}

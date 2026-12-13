#Requires -Version 7.2
[CmdletBinding()]
param([Parameter(Mandatory)][string]$Off, [Parameter(Mandatory)][string]$On)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
function Normalize($value, $root) { $value.Replace('/','\').Replace($root,'<BUILD>',[StringComparison]::OrdinalIgnoreCase) }
function CompileSettings($node, [string]$root, [bool]$world) {
    $items = foreach ($n in $node.SelectNodes('*')) {
        $cond = $n.GetAttribute('Condition')
        if ($cond -and $cond -notlike '*Release|x64*') { continue }
        $v = Normalize $n.InnerText $root
        if ($world) {
            if ($n.LocalName -in 'PrecompiledHeader','PrecompiledHeaderFile','PrecompiledHeaderOutputFile') { continue }
            if ($n.LocalName -eq 'ForcedIncludeFiles') {
                $v = ((@($v -split ';' | Where-Object {$_ -and $_ -ne '%(ForcedIncludeFiles)' -and $_ -notlike '<BUILD>\modules\world\CMakeFiles\opencv_world.dir\Release\cmake_pch.hxx'})) -join ';')
                if (!$v) { continue }
            }
        }
        "$($n.LocalName)=$v"
    }
    ($items | Sort-Object) -join '|'
}
function Inventory($dir, [bool]$on) {
    $root = (Resolve-Path -LiteralPath $dir).Path
    $cache = Get-Content -LiteralPath (Join-Path $root 'CMakeCache.txt')
    $homeEntry = @($cache | Where-Object { $_ -like 'CMAKE_HOME_DIRECTORY:INTERNAL=*' })
    if ($homeEntry.Count -ne 1 -or 'ENABLE_PRECOMPILED_HEADERS:BOOL=ON' -notin $cache) { throw 'Expected common source and global PCH option ON' }
    $src = $homeEntry[0].Substring($homeEntry[0].IndexOf('=') + 1)
    if ((git -C $src rev-parse HEAD) -cne 'fed20f60e9b4953834ae35f9bf98325401c4d01b' -or
        @(git -C $src status --porcelain --untracked-files=no).Count) { throw 'Expected clean pinned product source' }
    $rows = [Collections.Generic.List[string]]::new()
    $worldInputs = 0; $create = 0; $uses = 0
    $projects = @(Get-ChildItem -LiteralPath $root -Recurse -File -Filter '*.vcxproj' | Where-Object FullName -notlike '*\CMakeFiles\*')
    foreach ($p in $projects) {
        $id = [IO.Path]::GetRelativePath($root,$p.FullName)
        $world = $id -eq 'modules\world\opencv_world.vcxproj'
        [xml]$x = Get-Content -LiteralPath $p.FullName -Raw
        $rows.Add("Project:$id")
        $defs = @($x.SelectNodes("//*[local-name()='ItemDefinitionGroup' and contains(@Condition,'Release|x64')]/*[local-name()='ClCompile']"))
        foreach ($def in $defs) {
            if ($world) {
                $mode = $def.SelectSingleNode("*[local-name()='PrecompiledHeader']").InnerText
                if (($on -and $mode -ne 'Use') -or (!$on -and $mode -ne 'NotUsing')) { throw "Unexpected world mode $mode" }
            }
            $rows.Add("Defaults:$id|$(CompileSettings $def $root $world)")
        }
        foreach ($ref in $x.SelectNodes("//*[local-name()='ProjectReference']/@Include")) { $rows.Add("Ref:$id|$(Normalize $ref.Value $root)") }
        foreach ($unit in $x.SelectNodes("//*[local-name()='ClCompile' and @Include]")) {
            $name = Normalize $unit.GetAttribute('Include') $root
            if ($world -and $name -like '*\cmake_pch.cxx') {
                $creator = @($unit.SelectNodes("*[local-name()='PrecompiledHeader' and contains(@Condition,'Release|x64')]") | Where-Object InnerText -eq 'Create')
                if (!$on -or $creator.Count -ne 1) { throw 'Unexpected PCH creator' }
                $create++; continue
            }
            if ($world) {
                $worldInputs++
                if (@($unit.SelectNodes("*[local-name()='ForcedIncludeFiles' and contains(@Condition,'Release|x64')]") | Where-Object InnerText -like '*cmake_pch.hxx*').Count) { $uses++ }
            }
            $rows.Add("Unit:$id|$name|$(CompileSettings $unit $root $world)")
        }
    }
    if (!$worldInputs -or $create -ne [int]$on -or ($on -and !$uses) -or (!$on -and $uses)) { throw 'Unexpected native world PCH membership' }
    [pscustomobject]@{ source=$src; rows=@($rows | Sort-Object); projects=$projects.Count; worldInputs=$worldInputs; creators=$create; forcedIncludes=$uses }
}
$a=Inventory $Off $false
$b=Inventory $On $true
if ($a.source -cne $b.source) { throw 'The source paths differ' }
$diff = @(Compare-Object $a.rows $b.rows)
if ($diff.Count) { throw "Generated graph differs outside the PCH treatment ($($diff.Count) rows): $($diff[0].InputObject)" }
$a,$b | Select-Object projects,worldInputs,creators,forcedIncludes

#Requires -Version 7.2
[CmdletBinding()]
param([Parameter(Mandatory)][string]$Baseline, [Parameter(Mandatory)][string]$Candidate)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$a = (Resolve-Path -LiteralPath $Baseline).Path
$b = (Resolve-Path -LiteralPath $Candidate).Path
function Properties($doc, $kind, $root) {
    $items = @($doc.SelectNodes("//*[local-name()='ItemDefinitionGroup' and contains(@Condition,'Release|x64')]/*[local-name()='$kind']/*"))
    if (!$items.Count) { throw "No Release|x64 $kind settings" }
    @($items | ForEach-Object {
        # The two binary trees supply equivalent generated headers at different absolute paths.
        $v = $_.InnerText.Replace('/','\').Replace($root,'<BUILD>',[StringComparison]::OrdinalIgnoreCase)
        "$($_.LocalName)=$v"
    } | Sort-Object)
}
function Read-Project($path) { [xml](Get-Content -LiteralPath $path -Raw) }
function Refs($doc) {
    @($doc.SelectNodes("//*[local-name()='ProjectReference']/@Include") | ForEach-Object { [IO.Path]::GetFileName($_.Value) } | Sort-Object)
}
function Same($left,$right,$why) {
    if (($left -join "`n") -cne ($right -join "`n")) {
        throw "$why differs:`n$(Compare-Object @($left) @($right) | Out-String)"
    }
}
$graphs = foreach ($root in $a,$b) {
    $all = @(Get-ChildItem -LiteralPath $root -Recurse -File -Filter 'example_*.vcxproj')
    [pscustomobject]@{ files=$all; names=@($all.BaseName | Where-Object {$_ -notlike '*_pilot_obj'} | Sort-Object) }
}
Same $graphs[0].names $graphs[1].names 'sample target inventory'
$helpers = @($graphs[1].files | Where-Object BaseName -like '*_pilot_obj')
$names = @('example_cpp_detect_blob','example_cpp_detect_mser')
Same (@($helpers.BaseName | Sort-Object)) (@($names | ForEach-Object {"${_}_pilot_obj"} | Sort-Object)) 'helper inventory'
foreach ($name in $names) {
    $base = Read-Project ($graphs[0].files | Where-Object BaseName -eq $name).FullName
    $exe = Read-Project ($graphs[1].files | Where-Object BaseName -eq $name).FullName
    $obj = Read-Project ($helpers | Where-Object BaseName -eq "${name}_pilot_obj").FullName
    $xp = "//*[local-name()='ClCompile' and @Include]/@Include"
    Same @($base.SelectNodes($xp) | ForEach-Object Value) @($obj.SelectNodes($xp) | ForEach-Object Value) "$name C++ inputs"
    if ($exe.SelectNodes($xp).Count) { throw "$name would compile its source twice" }
    $baseRefs = @(Refs $base); $objRefs = @(Refs $obj); $exeRefs = @(Refs $exe)
    if ('opencv_world.vcxproj' -notin $baseRefs -or 'opencv_world.vcxproj' -in $objRefs -or "${name}_pilot_obj.vcxproj" -notin $exeRefs) { throw "$name reference graph is not the intended treatment" }
    Same $baseRefs @($exeRefs | Where-Object {$_ -ne "${name}_pilot_obj.vcxproj"}) "$name executable references"
    Same (Properties $base 'ClCompile' $a) (Properties $obj 'ClCompile' $b) "$name compiler options"
    "$name : source and Release compiler options matched; executable retains world reference."
}
"Sample executable targets: $($graphs[0].names.Count); candidate-only object targets: $($helpers.Count)."

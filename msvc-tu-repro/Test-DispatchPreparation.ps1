#Requires -Version 7.2
[CmdletBinding()]
param([Parameter(Mandatory)][string]$PreparedDirectory)
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop'
$dir=(Resolve-Path -LiteralPath $PreparedDirectory).Path
$m=Get-Content -Raw -LiteralPath (Join-Path $dir 'manifest.json') | ConvertFrom-Json
switch ($m.case) {
    'onnx' { $class='ONNXImporter2'; $signature='LayerParams& p, const NodeProto&' }
    'tflite' { $class='TFLiteImporter'; $signature='const Operator&, const std::string&, LayerParams& p' }
    default { throw 'Expected an ONNX or TFLite prepared input.' }
}
$lf=[string][char]10
$header=[IO.File]::ReadAllText((Join-Path $dir 'A\case.hpp'))
$reader=[IO.File]::ReadAllText((Join-Path $dir 'A\check.cpp'))
if ($header -cne [IO.File]::ReadAllText((Join-Path $dir 'B\case.hpp')) -or
    $reader -cne [IO.File]::ReadAllText((Join-Path $dir 'B\check.cpp')) -or
    !$header.Contains('using Handler = void ('+$class+'::*)('+$signature+');')) { throw 'Handler interface differs.' }
$prototypes=[Collections.Generic.HashSet[string]]::new([StringComparer]::Ordinal)
foreach ($v in [regex]::Matches($header,'(?m)^void (parse\w+)\(([^)]*)\);$')) {
    if ($v.Groups[2].Value -cne $signature -or !$prototypes.Add($v.Groups[1].Value)) { throw 'Invalid handler declaration.' }
}
$ids=[Collections.Generic.Dictionary[string,string]]::new([StringComparer]::Ordinal)
foreach ($v in [regex]::Matches($reader,'(?m)^void '+$class+'::(parse\w+)\(([^)]*)\) \{ p.tag=(\d+); \}$')) {
    if ($v.Groups[2].Value -cne $signature -or !$prototypes.Contains($v.Groups[1].Value)) { throw 'Definition does not match declaration.' }
    $ids.Add($v.Groups[1].Value,$v.Groups[3].Value)
}
if (!$ids.Count -or $ids.Count -ne $prototypes.Count) { throw 'Incomplete handler implementation.' }
$actions=[Collections.Generic.List[string]]::new()
$map=[Collections.Generic.SortedDictionary[string,string]]::new([StringComparer]::Ordinal)
foreach ($line in Get-Content -LiteralPath (Join-Path $dir 'A\case.cpp')) {
    if ($line -cnotmatch '^dispatch\[') { continue }
    if ($line -cnotmatch '::(parse\w+);$' -or !$ids.ContainsKey($Matches[1])) { throw 'Unknown baseline handler.' }
    $handler=$Matches[1]; $keys=[regex]::Matches($line,'\["([^"]+)"\]')
    for ($i=$keys.Count-1; $i -ge 0; $i--) {
        $key=$keys[$i].Groups[1].Value; $actions.Add($key+'|'+$handler); $map[$key]=$ids[$handler]
    }
}
$candidate=@(foreach ($line in Get-Content -LiteralPath (Join-Path $dir 'B\case.cpp')) {
    if ($line -cmatch ('^\{"([^"]+)",&'+$class+'::(parse\w+)\},$')) { $Matches[1]+'|'+$Matches[2] }
})
if ($actions.Count -ne $m.units -or ($actions -join $lf) -cne ($candidate -join $lf)) { throw 'Registration order or alias mapping differs.' }
$once=(($map.Keys | ForEach-Object { $_+[char]9+$map[$_] }) -join $lf)+$lf
if ([IO.File]::ReadAllText((Join-Path $dir 'expected.bin')) -cne ($once+$once)) { throw 'Incorrect two-call mapping oracle.' }
Write-Output "$($m.case): handler signatures, ordered assignments and both mapping outputs agree (source only)."

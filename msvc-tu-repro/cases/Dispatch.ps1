param([Parameter(Mandatory)][AllowEmptyString()][string[]]$Lines, [ValidateSet('onnx','tflite')][string]$Case)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$lf=[string][char]10
if ($Case -eq 'onnx') {
    $class='ONNXImporter2'; $method='void ONNXImporter2::buildDispatchMap_ONNX_AI()'
    $stop='^\s*std::vector<std::string> simpleLayers\s*\{'
    $signature='LayerParams& p, const NodeProto&'; $call='(importer.*entry.second)(p,NodeProto{});'
    $decl='using Domains = std::map<std::string, Dispatch>; void build(Domains& domains);'
    $begin='void build(Domains& domains) { Dispatch dispatch;'; $end='domains["ai.onnx"]=dispatch; }'
    $read='Domains domains; build(domains); if (domains.size()!=1) return false; const auto& data=domains.at("ai.onnx");'
} else {
    $class='TFLiteImporter'; $method='TFLiteImporter::DispatchMap TFLiteImporter::buildDispatchMap()'
    $stop='^\s*return dispatch;\s*$'
    $signature='const Operator&, const std::string&, LayerParams& p'; $call='(importer.*entry.second)(Operator{},entry.first,p);'
    $decl='Dispatch build();'
    $begin='Dispatch build() { static Dispatch dispatch; if (!dispatch.empty()) return dispatch;'; $end='return dispatch; }'
    $read='const auto data=build();'
}
$at=@(for ($i=0; $i -lt $Lines.Count; $i++) { if ($Lines[$i].Trim() -ceq $method) { $i } })
if ($at.Count -ne 1) { throw "Expected a unique $class registration function." }
$lo=$at[0]+1
while ($lo -lt $Lines.Count -and $Lines[$lo] -cnotmatch '^\s*dispatch\["') { $lo++ }
$prologue=(($Lines[($at[0]+1)..($lo-1)] -join ' ') -replace '\s+',' ').Trim()
$wanted=if ($Case -eq 'onnx') { '{ DispatchMap dispatch;' } else { '{ static DispatchMap dispatch; if (!dispatch.empty()) return dispatch;' }
if ($lo -ge $Lines.Count -or $prologue -cne $wanted) { throw "Unexpected $class dispatch lifetime." }
$hi=$lo
while ($hi -lt $Lines.Count -and $Lines[$hi] -cnotmatch $stop) { $hi++ }
if ($hi -ge $Lines.Count -or $hi -eq $lo) { throw 'Registration boundary missing.' }
$text=([regex]::Replace(($Lines[$lo..($hi-1)] -join $lf),'(?m)//[^\n]*','')).Trim()
if (!$text.EndsWith(';')) { throw 'Incomplete registration statement.' }
$base=[Collections.Generic.List[string]]::new(); $descriptors=[Collections.Generic.List[string]]::new()
$mapping=[Collections.Generic.Dictionary[string,string]]::new([StringComparer]::Ordinal)
$handlers=[Collections.Generic.SortedSet[string]]::new([StringComparer]::Ordinal)
$pattern='^(?<chain>(?:dispatch\s*\[\s*"[A-Za-z0-9_]+"\s*\]\s*=\s*)+)&'+$class+'::(?<handler>[A-Za-z_]\w*)$'
foreach ($raw in $text.Split(';',[StringSplitOptions]::RemoveEmptyEntries)) {
    $stmt=$raw.Trim()
    if ($stmt -cnotmatch $pattern) { throw "Unmodelled $class statement in the pinned literal block." }
    $h=$Matches.handler; [void]$handlers.Add($h)
    $keys=@([regex]::Matches($Matches.chain,'"([A-Za-z0-9_]+)"') | ForEach-Object { $_.Groups[1].Value })
    $base.Add((($keys|ForEach-Object { 'dispatch["'+$_+'"] = ' }) -join '')+'&'+$class+'::'+$h+';')
    foreach ($k in $keys) { $mapping[$k]=$h }
    # C++17 evaluates the right-hand assignment before the left-hand one.
    for ($i=$keys.Count-1; $i -ge 0; $i--) { $descriptors.Add('{"'+$keys[$i]+'",&'+$class+'::'+$h+'},') }
}
if (!$mapping.Count) { throw 'Empty dispatch table.' }
$methods=@($handlers | ForEach-Object { 'void '+$_+'('+$signature+');' })
$header=(@('#pragma once','#include <cstdint>','#include <map>','#include <string>',
    'struct LayerParams { std::uint32_t tag=0; }; struct NodeProto {}; struct Operator {};',
    ('struct '+$class+' {')) + $methods + @('};',('using Handler = void ('+$class+'::*)('+$signature+');'),
    'using Dispatch = std::map<std::string,Handler>;',$decl)) -join $lf
$a=(@('#include "case.hpp"',$begin)+$base.ToArray()+@($end)) -join $lf
$b=(@('#include "case.hpp"',$begin,'struct Binding { const char* key; Handler handler; };',
    'static constexpr Binding entries[] = {')+$descriptors.ToArray()+@('};',
    'for (const auto& entry : entries) dispatch[entry.key] = entry.handler;',$end)) -join $lf
$ids=[Collections.Generic.Dictionary[string,int]]::new([StringComparer]::Ordinal); $defs=[Collections.Generic.List[string]]::new()
foreach ($h in $handlers) {
    $ids[$h]=$ids.Count+1
    $defs.Add('void '+$class+'::'+$h+'('+$signature+') { p.tag='+$ids[$h]+'; }')
}
$check=(@('#include "driver.hpp"','#include "case.hpp"')+$defs.ToArray()+@(
    'bool emit(std::ostream& out) {',($class+' importer;'),'for (unsigned pass=0; pass<2; ++pass) {',$read,
    'if (data.count("__not_registered__")) return false;',
    'for (const auto& entry : data) { if (!entry.second) return false; LayerParams p;',$call,
    'out << entry.first << char(9) << p.tag << char(10);','} } return true; }')) -join $lf
$names=[string[]]$mapping.Keys; [array]::Sort($names,[StringComparer]::Ordinal)
$oracle=(($names | ForEach-Object { $_+[char]9+$ids[$mapping[$_]] }) -join $lf)+$lf
[pscustomobject]@{HeaderA=$header; HeaderB=$header; SourceA=$a; SourceB=$b; Check=$check
    Expected=[Text.Encoding]::ASCII.GetBytes($oracle+$oracle); Units=$descriptors.Count
    Explanation="Literal $class registration block only; two passes over the sorted key-to-invoked-handler map. Parsing and inference are not simulated."}

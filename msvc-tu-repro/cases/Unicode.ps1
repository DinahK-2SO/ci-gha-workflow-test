param([Parameter(Mandatory)][AllowEmptyString()][string[]]$Lines, [switch]$ConstantBacking)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$head = @($Lines | Select-String -CaseSensitive -Pattern '^const std::initializer_list<std::pair<uint32_t,\s*uint16_t>> unicode_ranges_flags\s*=\s*\{')
if ($head.Count -ne 1) { throw 'Expected one pinned flags table.' }
$starts=[Collections.Generic.List[uint32]]::new(); $flags=[Collections.Generic.List[uint16]]::new()
$literals=[Collections.Generic.List[string]]::new()
for ($i=$head[0].LineNumber; $i -lt $Lines.Count; $i++) {
    if ($Lines[$i] -match '^\s*\};\s*$') { break }
    if ($Lines[$i] -notmatch '^\s*(\{(0x[0-9a-f]+),\s*(0x[0-9a-f]+)\},?)\s*(?://.*)?$') { throw "Invalid entry on line $($i+1)." }
    $literal=$Matches[1]; $start=[Convert]::ToUInt32($Matches[2],16); $flag=[Convert]::ToUInt16($Matches[3],16)
    if ($starts.Count -and $start -le $starts[-1]) { throw 'Unexpected range order.' }
    $starts.Add($start); $flags.Add($flag); $literals.Add($literal)
}
$limit=0x110000
if ($i -eq $Lines.Count -or $starts.Count -lt 2 -or $starts[0] -ne 0 -or $starts[-1] -ne $limit) { throw 'Missing range endpoints.' }
$header=@'
#pragma once
#include <cstdint>
#include <initializer_list>
#include <unordered_map>
#include <unordered_set>
#include <utility>
#include <vector>
@ENTRY@
extern const std::initializer_list<Row> table;
'@
$source='#include "case.hpp"'+[char]10+'const std::initializer_list<Row> table = {'+[char]10+($literals -join [char]10)+[char]10+'};'
$check=@'
#include "driver.hpp"
#include "case.hpp"
static void field(std::ostream& out, std::uint32_t x, unsigned bytes) {
    for (unsigned i=0; i<bytes; ++i) out.put(static_cast<char>((x >> (8*i)) & 255));
}
bool emit(std::ostream& out) {
    if (table.size()<2 || table.begin()->first!=0 || (table.end()-1)->first!=0x110000u) return false;
    for (const auto& r : table) { field(out,r.first,4); field(out,r.second,2); }
    for (auto it=table.begin(); it+1!=table.end(); ++it) {
        if (it->first >= (it+1)->first) return false;
        for (auto cp=it->first; cp<(it+1)->first; ++cp) field(out,it->second,2);
    }
    return true;
}
'@
$mem=[IO.MemoryStream]::new(); $w=[IO.BinaryWriter]::new($mem)
try {
    for ($j=0; $j -lt $starts.Count; $j++) { $w.Write($starts[$j]); $w.Write($flags[$j]) }
    $expanded=[byte[]]::new(2*$limit); $j=$starts.Count-2
    for ($cp=$limit-1; $cp -ge 0; $cp--) {
        if ($cp -lt $starts[$j]) { $j-- }
        $expanded[2*$cp]=[byte]($flags[$j] -band 255); $expanded[2*$cp+1]=[byte]($flags[$j] -shr 8)
    }
    $w.Write($expanded); $w.Flush(); $expected=$mem.ToArray()
} finally { $w.Dispose(); $mem.Dispose() }
$pairHeader=$header.Replace('@ENTRY@','using Row = std::pair<std::uint32_t, std::uint16_t>;')
$headerB=$header.Replace('@ENTRY@','struct Row { std::uint32_t first; std::uint16_t second; };')
$sourceA=$source
$sourceB=$source
if ($ConstantBacking) {
    $headerB=$pairHeader
    $backing=$source.Replace('const std::initializer_list<Row> table =','static @QUALIFIER@ std::initializer_list<Row> backing =')+
        [char]10+'const std::initializer_list<Row> table = backing;'
    $sourceA=$backing.Replace('@QUALIFIER@','const')
    $sourceB=$backing.Replace('@QUALIFIER@','constexpr')
}
[pscustomobject]@{HeaderA=$pairHeader; HeaderB=$headerB
    SourceA=$sourceA; SourceB=$sourceB; Check=$check; Expected=$expected; Units=$starts.Count
    Explanation='All ordered start/flag pairs including sentinel, then all expanded base flags; little-endian fields, no struct padding.'}

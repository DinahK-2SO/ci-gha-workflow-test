param([Parameter(Mandatory)][AllowEmptyString()][string[]]$Lines)
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop'
$lf=[string][char]10; $limit=0x110000
$names='unicode_map_lowercase','unicode_map_uppercase','unicode_ranges_spacing_mark'
$tables=@{}; $definitions=[Collections.Generic.List[string]]::new()
$stream=[IO.MemoryStream]::new(); $writer=[IO.BinaryWriter]::new($stream)
try {
    foreach ($name in $names) {
        $head=@($Lines|Select-String -CaseSensitive -Pattern ('^const std::initializer_list<std::pair<uint32_t,\s*uint32_t>> '+$name+'\s*=\s*\{'))
        if ($head.Count -ne 1) { throw "Expected one definition: $name." }
        $first=[Collections.Generic.List[uint32]]::new(); $second=[Collections.Generic.List[uint32]]::new()
        $rows=[Collections.Generic.List[string]]::new()
        for ($i=$head[0].LineNumber; $i -lt $Lines.Count -and $Lines[$i] -notmatch '^\s*\};\s*$'; $i++) {
            if ($Lines[$i] -notmatch '^\s*(\{(0x[0-9a-f]+),\s*(0x[0-9a-f]+)\},?)\s*(?://.*)?$') { throw "Unparsed $name entry at line $($i+1)." }
            $literal=$Matches[1]; $key=[Convert]::ToUInt32($Matches[2],16); $value=[Convert]::ToUInt32($Matches[3],16)
            if ($key -ge $limit -or $value -ge $limit -or ($first.Count -and $key -le $first[-1])) { throw "Invalid key/range in $name." }
            if ($name -eq $names[2] -and ($value -lt $key -or ($second.Count -and $key -le $second[-1]))) { throw 'Overlapping or reversed spacing ranges.' }
            $first.Add($key); $second.Add($value); $rows.Add($literal)
        }
        if (!$rows.Count -or $i -eq $Lines.Count) { throw "Empty or unterminated $name." }
        $tables[$name]=@{First=$first;Second=$second}
        $writer.Write([uint32]$first.Count)
        for ($j=0; $j -lt $first.Count; $j++) { $writer.Write($first[$j]); $writer.Write($second[$j]) }
        $definitions.Add('const std::initializer_list<Row> '+$name+' = {'+$lf+($rows -join $lf)+$lf+'};')
    }
    $spacing=[byte[]]::new($limit); $sp=$tables[$names[2]]
    for ($i=0; $i -lt $sp.First.Count; $i++) { [array]::Fill($spacing,[byte]1,[int]$sp.First[$i],[int]($sp.Second[$i]-$sp.First[$i]+1)) }
    $lower=$tables[$names[0]]; $idx=0
    for ($cp=0; $cp -lt $limit; $cp++) {
        if ($idx -lt $lower.First.Count -and $lower.First[$idx] -eq $cp) { $writer.Write($lower.Second[$idx]); $idx++ }
        else { $writer.Write([uint32]$cp) }
        $writer.Write($spacing[$cp])
    }
    $writer.Flush(); $expected=$stream.ToArray()
} finally { $writer.Dispose(); $stream.Dispose() }
$header=@'
#pragma once
#include <cstdint>
#include <initializer_list>
#include <unordered_map>
#include <unordered_set>
#include <utility>
#include <vector>
@ENTRY@
'@
$header+=$lf+(($names|ForEach-Object {'extern const std::initializer_list<Row> '+$_+';'}) -join $lf)
$source='#include "case.hpp"'+$lf+($definitions -join $lf)
$check=@'
#include "driver.hpp"
#include "case.hpp"
#include <algorithm>
static void u32(std::ostream& out, std::uint32_t x) {
    for (unsigned i=0; i<4; ++i) out.put(static_cast<char>((x >> (8*i)) & 255));
}
bool emit(std::ostream& out) {
    for (const auto* table : {&unicode_map_lowercase, &unicode_map_uppercase, &unicode_ranges_spacing_mark}) {
        u32(out,static_cast<std::uint32_t>(table->size()));
        for (const auto& entry : *table) { u32(out,entry.first); u32(out,entry.second); }
    }
    for (std::uint32_t cp=0; cp<0x110000u; ++cp) {
        auto it=std::lower_bound(unicode_map_lowercase.begin(),unicode_map_lowercase.end(),cp,
            [](const Row& x,std::uint32_t k){return x.first<k;});
        u32(out,it!=unicode_map_lowercase.end() && it->first==cp ? it->second : cp);
        auto sp=std::upper_bound(unicode_ranges_spacing_mark.begin(),unicode_ranges_spacing_mark.end(),cp,
            [](std::uint32_t k,const Row& x){return k<x.first;});
        out.put(static_cast<char>(sp!=unicode_ranges_spacing_mark.begin() && cp<=(sp-1)->second));
    }
    return true;
}
'@
[pscustomobject]@{HeaderA=$header.Replace('@ENTRY@','using Row = std::pair<std::uint32_t, std::uint32_t>;')
    HeaderB=$header.Replace('@ENTRY@','struct Row { std::uint32_t first; std::uint32_t second; };')
    SourceA=$source;SourceB=$source;Check=$check;Expected=$expected;Units=($tables.Values|ForEach-Object {$_.First.Count}|Measure-Object -Sum).Sum
    Explanation='All three ordered maps and exhaustive lowercase and spacing-range lookup outputs. This tests map membership, not the additional tokenizer unsafe-range policy.'}

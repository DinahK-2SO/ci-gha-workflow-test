param([Parameter(Mandatory)][AllowEmptyString()][string[]]$Lines)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$lf=[string][char]10
$body=$Lines -join $lf
$fn=$body.IndexOf('void binary_forward_impl(', [StringComparison]::Ordinal)
if ($fn -lt 0) { throw 'Pinned binary_forward_impl unavailable.' }
$lo=$body.IndexOf('std::vector<int> shape(shape_in.begin()', $fn, [StringComparison]::Ordinal)
if ($lo -lt 0) { throw 'Shape prefix unavailable.' }
$hi=$body.IndexOf('ndims = (int)shape.size();', $lo, [StringComparison]::Ordinal)
if ($hi -le $lo) { throw 'Shape prefix terminator unavailable.' }
$prefix=$body.Substring($lo,$hi-$lo).Trim()
if ($prefix -match '\b(?:T|RESULT_T|Functor|op|sizeof)\b' -or
    !$prefix.Contains('step2.erase(') -or !$prefix.Contains('shape.erase(')) { throw 'Shape prefix is not the expected type-independent region.' }
$header=@'
#pragma once
#include <cstddef>
#include <cstdint>
#include <vector>
struct Geometry {
    std::vector<int> shape;
    std::vector<std::size_t> step1, step2, step;
};
struct Probe { Geometry layout; int scalar; };
Probe evaluate(const Geometry&, unsigned tag);
'@
$locals=@'
int ndims=static_cast<int>(in.shape.size());
const auto& shape_in=in.shape;
const auto& step1_in=in.step1;
const auto& step2_in=in.step2;
const auto& step_in=in.step;
'@
$value='Geometry{std::move(shape),std::move(step1),std::move(step2),std::move(step)}'
$common=@'
#include "case.hpp"
#include <functional>
#include <stdexcept>
#include <utility>
using std::size_t;
@HELPER@
template<class T,class R,class F> static Probe typed(const Geometry& in, F f) {
    @PLAN@
    return {std::move(plan),static_cast<int>(static_cast<R>(f(T{2},T{3})))};
}
Probe evaluate(const Geometry& in,unsigned tag) {
    switch(tag) {
    @CALLS@
    default: throw std::invalid_argument("tag");
    }
}
'@
$ops=@(
    @{T='std::int8_t'; R='std::int8_t'; F='plus'; V=5},
    @{T='std::int16_t'; R='bool'; F='equal_to'; V=0},
    @{T='std::int32_t'; R='bool'; F='less'; V=1},
    @{T='std::uint32_t'; R='std::uint32_t'; F='multiplies'; V=6},
    @{T='float'; R='float'; F='plus'; V=5},
    @{T='float'; R='bool'; F='greater'; V=0},
    @{T='double'; R='bool'; F='less'; V=1},
    @{T='double'; R='double'; F='multiplies'; V=6}
)
$calls=@(for ($i=0; $i -lt $ops.Count; $i++) {
    $o=$ops[$i]; "case $($i): return typed<$($o.T),$($o.R)>(in,std::$($o.F)<$($o.T)>{});"
}) -join $lf
$common=$common.Replace('@CALLS@',$calls)
$prep=$locals+$lf+$prefix
$a=$common.Replace('@HELPER@','').Replace('@PLAN@',$prep+$lf+'Geometry plan='+$value+';')
$helper='static Geometry collapse(const Geometry& in) {'+$lf+$prep+$lf+'return '+$value+'; }'
$b=$common.Replace('@HELPER@',$helper).Replace('@PLAN@','Geometry plan=collapse(in);')
$cases=@(
    @{S=2,3,4; L=48,16,4; R=48,16,4; O=48,16,4},
    @{S=2,3,4; L=0,16,4; R=48,16,4; O=48,16,4},
    @{S=2,3,4; L=64,16,4; R=48,0,4; O=64,16,4},
    @{S=1,4,1; L=0,2,0; R=8,2,2; O=8,2,2},
    @{S=2,3; L=0,0; R=3,1; O=3,1},
    @{S=@(4); L=@(2); R=@(0); O=@(2)}
)
$geometry=@(foreach ($g in $cases) { '{'+((@('S','L','R','O') | ForEach-Object { '{'+($g[$_] -join ',')+'}' }) -join ',')+'},' }) -join $lf
$check=@'
#include "driver.hpp"
#include "case.hpp"
static std::size_t offset(std::size_t i,const std::vector<int>& shape,const std::vector<std::size_t>& strides) {
    std::size_t result=0;
    for (auto k=shape.size(); k>0; --k) {
        const auto n=static_cast<std::size_t>(shape[k-1]);
        result+=(i%n)*strides[k-1]; i/=n;
    }
    return result;
}
bool emit(std::ostream& out) {
    const Geometry inputs[]={@CASES@};
    unsigned id=0;
    for (const auto& input: inputs) {
        for (unsigned tag=0; tag<@TAGS@; ++tag) {
            const auto v=evaluate(input,tag);
            const auto& g=v.layout;
            const auto n=g.shape.size();
            if (!n || g.step1.size()!=n || g.step2.size()!=n || g.step.size()!=n) return false;
            std::size_t count=1, expected=1;
            for (auto extent: input.shape) expected*=extent;
            for (auto extent: g.shape) { if (extent<=0 || count>expected/static_cast<std::size_t>(extent)) return false; count*=extent; }
            if (count!=expected) return false;
            for (std::size_t i=0; i<count; ++i)
                out << id << char(9) << tag << char(9) << i << char(9) << offset(i,g.shape,g.step1)
                    << char(9) << offset(i,g.shape,g.step2) << char(9) << offset(i,g.shape,g.step)
                    << char(9) << v.scalar << char(10);
        }
        ++id;
    }
    return true;
}
'@
$check=$check.Replace('@CASES@',$geometry).Replace('@TAGS@',[string]$ops.Count)
# The oracle enumerates the original, uncollapsed coordinates, not the C++ transformation.
$expected=[Text.StringBuilder]::new()
for ($id=0; $id -lt $cases.Count; $id++) {
    $g=$cases[$id]; $count=1; foreach ($n in $g.S) { $count*=$n }
    for ($tag=0; $tag -lt $ops.Count; $tag++) {
        for ($i=0; $i -lt $count; $i++) {
            $rest=$i; $l=0; $r=0; $o=0
            for ($k=$g.S.Count-1; $k -ge 0; $k--) {
                $coord=$rest%$g.S[$k]; $rest=[int][Math]::Floor($rest/$g.S[$k])
                $l+=$coord*$g.L[$k]; $r+=$coord*$g.R[$k]; $o+=$coord*$g.O[$k]
            }
            [void]$expected.Append((@($id,$tag,$i,$l,$r,$o,$ops[$tag].V) -join [char]9)+$lf)
        }
    }
}
[pscustomobject]@{HeaderA=$header; HeaderB=$header; SourceA=$a; SourceB=$b; Check=$check
    Expected=[Text.Encoding]::ASCII.GetBytes($expected.ToString()); Units=$ops.Count
    Explanation='Pinned dimension-collapse prefix; per-coordinate byte offsets and a typed arithmetic probe. No claim about the full tensor kernel.'}

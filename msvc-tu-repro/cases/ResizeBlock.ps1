param([Parameter(Mandatory)][AllowEmptyString()][string[]]$Lines)
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop'
if (![BitConverter]::IsLittleEndian) { throw 'The target oracle requires little-endian field encoding.' }
$lf=[string][char]10; $source=$Lines -join $lf
$start=$source.IndexOf('void resizeNearest(', [StringComparison]::Ordinal)
if ($start -lt 0) { throw 'Missing pinned nearest resize.' }
$block=$source.IndexOf('if (inp.shape().layout == DATA_LAYOUT_BLOCK) {',$start,[StringComparison]::Ordinal)
if ($block -lt 0) { throw 'Missing blocked path.' }
$lo=$source.IndexOf('for (int plane = range.start; plane < range.end; ++plane)', $block,[StringComparison]::Ordinal)
if ($lo -lt 0) { throw 'Missing range worker.' }
$hi=$source.IndexOf('}, kResizeNumStripes);',$lo,[StringComparison]::Ordinal)
if ($hi -lt 0 -or !$source.Substring($block,$lo-$block).Contains('T ext = saturate_cast<T>(extrapolation_value);')) { throw 'Unexpected typed conversion or range boundary.' }
$loop=$source.Substring($lo,$hi-$lo).Trim()
$store='for (int c0 = 0; c0 < C0; ++c0) outPix[c0] = ext;'
if ([regex]::Matches($loop,[regex]::Escape($store)).Count -ne 2 -or
    !$loop.Contains('tf_crop_and_resize_mode && iy == -1') -or !$loop.Contains('tf_crop_and_resize_mode && ix == -1') -or
    !$loop.Contains('memcpy(outRow + ox * outStep3, inRow + ix * inStep3, C0bytes);')) { throw 'Unexpected copy/fill sites.' }
$shared=$loop.Replace('const T* inRow','const unsigned char* inRow').Replace('T* outRow','unsigned char* outRow').Replace('T* outPix','unsigned char* outPix').Replace($store,'assign(outPix, C0, typedFill);')
if ($shared -cmatch '\b(?:T|ext)\b') { throw 'Unmodelled typed work remains in the proposed shared loop.' }
$types=[ordered]@{int8_t='std::int8_t';uint8_t='std::uint8_t';hfloat='H16';bfloat='B16';float='float';int32_t='std::int32_t';int64_t='std::int64_t'}
$actual=@([regex]::Matches($source,'\bresizeNearest<(\w+)>\(')|ForEach-Object {$_.Groups[1].Value}|Sort-Object -Unique)
if (@(Compare-Object @($types.Keys) $actual -CaseSensitive).Count) { throw 'Depth dispatch at the pin differs from the fixture.' }
$header=@'
#pragma once
#include <cstddef>
#include <cstdint>
#include <vector>
struct H16 { std::uint16_t bits; };
struct B16 { std::uint16_t bits; };
static_assert(sizeof(H16)==2 && sizeof(B16)==2, "half representations");
struct Range { int start, end; };
struct Plan { int N,C1,C0,H,W; std::vector<int> mapY,mapX; bool crop; };
void render(unsigned depth,const Plan& p,const void* input,void* output,const void* typedFill,Range range);
'@
$common=@'
#include "case.hpp"
#include <cstring>
#include <stdexcept>
using std::size_t;
using std::memcpy;
@WORKER@
void render(unsigned depth,const Plan& p,const void* input,void* output,const void* typedFill,Range range) {
    switch(depth) {
    @DISPATCH@
    default: throw std::invalid_argument("depth");
    }
}
'@
$setup=@'
    const int C1=p.C1,C0=p.C0,outH=static_cast<int>(p.mapY.size()),outW=static_cast<int>(p.mapX.size());
    const auto& mapY=p.mapY; const auto& mapX=p.mapX;
    const bool tf_crop_and_resize_mode=p.crop;
    const size_t inStep3=C0*unit,inStep2=p.W*inStep3,inStep1=p.H*inStep2,inStep0=C1*inStep1;
    const size_t outStep3=C0*unit,outStep2=outW*outStep3,outStep1=outH*outStep2,outStep0=C1*outStep1;
'@
$aWorker=@'
template<class T> static void worker(const Plan& p,const void* input,void* output,const void* typedFill,Range range) {
    const T* inptr0=static_cast<const T*>(input); T* outptr0=static_cast<T*>(output);
    const T ext=*static_cast<const T*>(typedFill);
    constexpr size_t unit=1;
'@
$aWorker+=$lf+$setup+$lf+'    const size_t C0bytes=p.C0*sizeof(T);'+$lf+$loop+$lf+'}'
$bWorker=@'
template<class T> static void fillPixel(unsigned char* address,int count,const void* value) {
    auto* out=static_cast<T*>(static_cast<void*>(address));
    const T ext=*static_cast<const T*>(value);
    for (int i=0;i<count;++i) out[i]=ext;
}
using Fill=void(*)(unsigned char*,int,const void*);
static void worker(const Plan& p,const void* input,void* output,const void* typedFill,Range range,size_t unit,Fill assign) {
    const auto* inptr0=static_cast<const unsigned char*>(input); auto* outptr0=static_cast<unsigned char*>(output);
'@
$bWorker+=$lf+$setup+$lf+'    const size_t C0bytes=p.C0*unit;'+$lf+$shared+$lf+'}'
$da=@();$db=@();$calls=@();$tag=0
foreach ($key in $types.Keys) {
    $t=$types[$key]
    $da+="case $($tag): return worker<$t>(p,input,output,typedFill,range);"
    $db+="case $($tag): return worker(p,input,output,typedFill,range,sizeof($t),fillPixel<$t>);"
    $tag++
}
$a=$common.Replace('@WORKER@',$aWorker).Replace('@DISPATCH@',($da -join $lf))
$b=$common.Replace('@WORKER@',$bWorker).Replace('@DISPATCH@',($db -join $lf))

function Get-ValueBytes([string]$Type,[int]$V) {
    switch ($Type) {
        int8_t { return ,([byte[]]@([byte]($V -band 255))) }
        uint8_t { return ,([byte[]]@([byte][Math]::Clamp($V,0,255))) }
        hfloat { return ,([BitConverter]::GetBytes([BitConverter]::HalfToUInt16Bits([Half]::Parse($V.ToString([Globalization.CultureInfo]::InvariantCulture),[Globalization.CultureInfo]::InvariantCulture)))) }
        bfloat {
            $bits=[BitConverter]::SingleToUInt32Bits([single]$V)
            if (($bits -band 65535) -ne 0) { throw 'Use an exactly representable bfloat test value.' }
            return ,([BitConverter]::GetBytes([uint16]($bits -shr 16)))
        }
        float { return ,([BitConverter]::GetBytes([single]$V)) }
        int32_t { return ,([BitConverter]::GetBytes([int]$V)) }
        int64_t { return ,([BitConverter]::GetBytes([long]$V)) }
        default { throw "Unknown depth $Type." }
    }
}
function Get-Literal([string]$Type,[int]$V) {
    if ($Type -in 'hfloat','bfloat') { return $types[$Type]+'{'+[BitConverter]::ToUInt16((Get-ValueBytes $Type $V),0)+'}' }
    if ($Type -eq 'uint8_t') { return [string][Math]::Clamp($V,0,255) }
    return [string]$V
}
# The asymmetric/floor upsample and the crop ROI [-0.5,1.5] use exact coordinates on a three-element axis.
$ordinary=0,0,1,1,2,2; $crop=-1,0,1,2,-1
$plans=@(@{Y=$ordinary;X=$ordinary;Crop=$false},@{Y=$crop;X=$crop;Crop=$true})
$specs=@(foreach($p in $plans){'{2,2,4,3,3,{'+($p.Y -join ',')+'},{'+($p.X -join ',')+'},'+$p.Crop.ToString().ToLowerInvariant()+'},'})
$check=@'
#include "case.hpp"
#include "driver.hpp"
template<class T> static void verify(std::ostream& out,unsigned depth,const T* values,const T* fills) {
    const Plan plans[]={@PLANS@};
    for (const auto& p:plans) {
        std::vector<T> input(static_cast<std::size_t>(p.N*p.C1*p.H*p.W*p.C0));
        for (std::size_t i=0;i<input.size();++i) input[i]=values[(17*i)%97];
        const int planes=p.N*p.C1*static_cast<int>(p.mapY.size());
        for (int f=0;f<2;++f) {
            std::vector<T> result(static_cast<std::size_t>(planes)*p.mapX.size()*p.C0);
            render(depth,p,input.data(),result.data(),fills+f,{0,planes/2});
            render(depth,p,input.data(),result.data(),fills+f,{planes/2,planes});
            out.write(reinterpret_cast<const char*>(result.data()),static_cast<std::streamsize>(result.size()*sizeof(T)));
        }
    }
}
bool emit(std::ostream& out) {
    @CASES@
    return true;
}
'@
$mem=[IO.MemoryStream]::new()
try {
    $tag=0
    foreach($key in $types.Keys) {
        $t=$types[$key]; $data=@{}; $literals=@(foreach($v in 3..99){$data[$v]=Get-ValueBytes $key $v;Get-Literal $key $v})
        $fills=@(foreach($v in 1,-2){$data[$v]=Get-ValueBytes $key $v;Get-Literal $key $v})
        $calls+='{ const '+$t+' values[]={'+($literals -join ',')+'}; const '+$t+' fills[]={'+($fills -join ',')+'}; verify(out,'+$tag+',values,fills); }'
        foreach($p in $plans){foreach($f in 1,-2){foreach($n in 0,1){foreach($c in 0,1){foreach($y in $p.Y){foreach($x in $p.X){foreach($lane in 0..3) {
            $v=if($p.Crop -and ($y -eq -1 -or $x -eq -1)) { $f }
                else { $idx=(((($n*2+$c)*3+$y)*3+$x)*4+$lane); 3+(17*$idx)%97 }
            $bytes=$data[$v]; $mem.Write($bytes,0,$bytes.Length)
        }}}}}}}; $tag++
    }
    $expected=$mem.ToArray()
} finally { $mem.Dispose() }
$check=$check.Replace('@PLANS@',($specs -join $lf)).Replace('@CASES@',($calls -join $lf))
[pscustomobject]@{HeaderA=$header;HeaderB=$header;SourceA=$a;SourceB=$b;Check=$check;Expected=$expected;Units=$types.Count
    Explanation='Pinned nearest blocked-plane loop, typed fill vs shared byte strides plus typed fill callback. Finite, preconverted payloads; map construction, parallel scheduling, actual OpenCV conversions and other interpolation modes are not timed.'}

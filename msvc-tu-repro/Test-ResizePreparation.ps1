#Requires -Version 7.2
[CmdletBinding()]
param([Parameter(Mandatory)][string]$PreparedDirectory)
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop'
$dir=(Resolve-Path -LiteralPath $PreparedDirectory).Path
$m=Get-Content -Raw -LiteralPath (Join-Path $dir 'manifest.json')|ConvertFrom-Json -AsHashtable
if ($m.case -ne 'resize-block' -or $m.stage -ne 'prepared-only' -or ![BitConverter]::IsLittleEndian) { throw 'Expected a prepared little-endian resize-block case.' }
$typed=@{}; $callbacks=@{}
foreach ($line in Get-Content -LiteralPath (Join-Path $dir 'A\case.cpp')) {
    if ($line -cmatch '^\s*case (\d+): return worker<([^>]+)>\(') { $typed.Add($Matches[1],$Matches[2]) }
}
foreach ($line in Get-Content -LiteralPath (Join-Path $dir 'B\case.cpp')) {
    if ($line -cmatch '^\s*case (\d+): return worker\(.*sizeof\(([^)]+)\),fillPixel<([^>]+)>\);') {
        $tag=$Matches[1]; $widthType=$Matches[2]; $fillType=$Matches[3]
        if ($typed[$tag] -cne $widthType -or $typed[$tag] -cne $fillType) { throw "Depth $tag lost its typed fill callback." }
        $callbacks.Add($tag,$fillType)
    }
}
if ($typed.Count -ne $m.units -or $callbacks.Count -ne $typed.Count -or
    !$callbacks.ContainsValue('H16') -or !$callbacks.ContainsValue('B16')) { throw 'Incomplete resize dispatch.' }
function Get-Field([string]$Type,[int]$V) {
    if ($Type -in 'hfloat','bfloat') {
        # All fixture values are nonzero and exactly representable. Assemble
        # sign, biased exponent and fraction independently of the preparer.
        $abs=[Math]::Abs($V); $e=0; while ((1 -shl ($e+1)) -le $abs) { $e++ }
        $mant=if ($Type -eq 'hfloat') {10} else {7}; $bias=if ($Type -eq 'hfloat') {15} else {127}
        $fraction=(($abs-(1 -shl $e)) -shl $mant) / (1 -shl $e)
        if ($fraction -ne [Math]::Floor($fraction)) { throw 'Inexact half-format reference value.' }
        $sign=if ($V -lt 0) {0x8000} else {0}
        return ,([BitConverter]::GetBytes([uint16]($sign -bor (($e+$bias) -shl $mant) -bor [int]$fraction)))
    }
    switch ($Type) {
        int8_t { return ,([byte[]]@([byte]($V -band 255))) }
        uint8_t { return ,([byte[]]@([byte][Math]::Max(0,$V))) }
        float { return ,([BitConverter]::GetBytes([single]$V)) }
        int32_t { return ,([BitConverter]::GetBytes([int]$V)) }
        int64_t { return ,([BitConverter]::GetBytes([long]$V)) }
        default { throw "Unknown type $Type." }
    }
}
$expected=[IO.File]::ReadAllBytes((Join-Path $dir 'expected.bin')); $cursor=0
$cropFills=@{}
foreach ($type in 'int8_t','uint8_t','hfloat','bfloat','float','int32_t','int64_t') {
    $w=(Get-Field $type 1).Length; $pixel=4*$w
    $src=[byte[]]::new(4*3*3*$pixel)
    for ($i=0; $i -lt $src.Length/$w; $i++) {
        $v=Get-Field $type (3+(17*$i)%97); $v.CopyTo($src,$i*$w)
    }
    foreach ($crop in $false,$true) {
        $n=if ($crop) {5} else {6}
        $map=@(for ($i=0;$i -lt $n;$i++) {
            $coord=if ($crop) { -0.5*2+$i*(1.5-(-0.5))*2/($n-1) } else { $i*0.5 }
            if ($crop -and ($coord -lt 0 -or $coord -ge 3)) {-1} else {[int][Math]::Floor($coord)}
        })
        foreach ($fill in 1,-2) {
            $field=Get-Field $type $fill; $fillPixel=[byte[]]::new($pixel)
            for ($k=0;$k -lt 4;$k++) { $field.CopyTo($fillPixel,$k*$w) }
            $block=[byte[]]::new(4*$n*$n*$pixel)
            for ($p=0;$p -lt 4*$n*$n;$p++) {
                $plane=[int][Math]::Floor($p/($n*$n)); $y=$map[([int][Math]::Floor($p/$n))%$n]; $x=$map[$p%$n]
                if ($y -eq -1 -or $x -eq -1) { $fillPixel.CopyTo($block,$p*$pixel) }
                else { [Buffer]::BlockCopy($src,(($plane*3+$y)*3+$x)*$pixel,$block,$p*$pixel,$pixel) }
            }
            if ($cursor+$block.Length -gt $expected.Length) { throw 'Truncated expected output.' }
            $slice=[byte[]]::new($block.Length); [Buffer]::BlockCopy($expected,$cursor,$slice,0,$slice.Length)
            if ([Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($slice)) -cne [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($block))) { throw "$type crop=$crop fill=$($fill): output bytes disagree." }
            if ($crop -and $fill -eq 1) { $cropFills[$type]=[Convert]::ToHexString([byte[]]$slice[0..($w-1)]) }
            $cursor+=$block.Length
        }
    }
}
if ($cursor -ne $expected.Length -or $cropFills.hfloat -ne '003C' -or $cropFills.bfloat -ne '803F') { throw 'Incomplete or indistinguishable half-format crop-fill oracle.' }
"All depth/layout/fill combinations match the independent pixel walk. At crop fill +1, binary16=003C and bfloat16=803F (little-endian bytes). Source model only."

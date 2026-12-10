#Requires -Version 7.2
[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidateSet('unicode','unicode-maps','unicode-constant-backing','onnx','broadcast','tflite','resize-block')][string]$Case,
    [Parameter(Mandatory)][string]$OpenCvRepository,
    [Parameter(Mandatory)][string]$OutputDirectory
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$pin = '8b5e51541d6ae89aa8a122558d86cec67301eeca'
$paths = @{
    unicode='modules/dnn/src/tokenizer/unicode-data.cpp'; onnx='modules/dnn/src/onnx/onnx_importer2.cpp'
    broadcast='modules/dnn/src/layers/nary_eltwise_layers.cpp'; tflite='modules/dnn/src/tflite/tflite_importer.cpp'
    'resize-block'='modules/dnn/src/layers/resize2_layer.cpp'
    'unicode-maps'='modules/dnn/src/tokenizer/unicode-data.cpp'
    'unicode-constant-backing'='modules/dnn/src/tokenizer/unicode-data.cpp'
}
$case = $Case.ToLowerInvariant()
$repo = (Resolve-Path -LiteralPath $OpenCvRepository).Path
$out = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputDirectory)
if (Test-Path -LiteralPath $out) { throw 'OutputDirectory must be new.' }
foreach ($dir in $PSScriptRoot,$repo) {
    if ($out.StartsWith($dir.TrimEnd('\')+'\',[StringComparison]::OrdinalIgnoreCase)) { throw 'Write generated files outside the package and OpenCV checkout.' }
}
$object = "$($pin):$($paths[$case])"
$blob = git -C $repo rev-parse --verify $object
if ($LASTEXITCODE -ne 0) { throw "Missing pinned source: $object" }
$lines = @(git -C $repo --no-pager show $object)
if ($LASTEXITCODE -ne 0) { throw "Cannot read pinned source: $object" }
$spec = switch ($case) {
    'unicode' { & (Join-Path $PSScriptRoot 'cases\Unicode.ps1') -Lines $lines }
    'unicode-constant-backing' { & (Join-Path $PSScriptRoot 'cases\Unicode.ps1') -Lines $lines -ConstantBacking }
    'unicode-maps' { & (Join-Path $PSScriptRoot 'cases\UnicodeMaps.ps1') -Lines $lines }
    'broadcast' { & (Join-Path $PSScriptRoot 'cases\Broadcast.ps1') -Lines $lines }
    'resize-block' { & (Join-Path $PSScriptRoot 'cases\ResizeBlock.ps1') -Lines $lines }
    default { & (Join-Path $PSScriptRoot 'cases\Dispatch.ps1') -Lines $lines -Case $case }
}
if (!$spec.Expected.Length -or !$spec.Units -or
    ($spec.HeaderA -ceq $spec.HeaderB -and $spec.SourceA -ceq $spec.SourceB)) { throw 'Empty oracle or indistinguishable variants.' }
$null = New-Item -ItemType Directory -Path $out
$hashes = [ordered]@{}
$driver = [IO.File]::ReadAllText((Join-Path $PSScriptRoot 'driver.hpp')).TrimEnd([char[]]@(13,10))
foreach ($v in 'A','B') {
    $dir = Join-Path $out $v
    $null = New-Item -ItemType Directory -Path $dir
    $sources = [ordered]@{'case.hpp'=$spec.("Header"+$v); 'case.cpp'=$spec.("Source"+$v); 'check.cpp'=$spec.Check; 'driver.hpp'=$driver}
    foreach ($name in $sources.Keys) {
        $file = Join-Path $dir $name
        [IO.File]::WriteAllText($file, $sources[$name].Replace([string][char]13,'')+[char]10, [Text.UTF8Encoding]::new($false))
        $hashes["$v/$name"] = (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash
    }
}
$oracle = Join-Path $out 'expected.bin'
[IO.File]::WriteAllBytes($oracle,$spec.Expected)
$hashes['expected.bin'] = (Get-FileHash -LiteralPath $oracle).Hash
[ordered]@{schema=1; stage='prepared-only'; case=$case; opencv=$pin; source=$paths[$case]; blob=$blob
    units=$spec.Units; explanation=$spec.Explanation; files=$hashes} | ConvertTo-Json -Depth 4 |
    Set-Content -Encoding utf8 -LiteralPath (Join-Path $out 'manifest.json')
Get-Item -LiteralPath (Join-Path $out 'manifest.json')

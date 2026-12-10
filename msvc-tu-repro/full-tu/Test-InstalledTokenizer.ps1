#Requires -Version 7.2
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$InstalledHeaders,
    [Parameter(Mandatory)][string]$ImportLibrary,
    [Parameter(Mandatory)][string[]]$ProductDll,
    [Parameter(Mandatory)][string]$ExtraRepository,
    [Parameter(Mandatory)][string]$WorkDirectory
)
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop'
$package=Split-Path -Parent $PSScriptRoot
Import-Module (Join-Path $package NativeToolchain.psm1)
$tools=Get-FixtureToolchain
foreach ($key in 'CL','_CL_','LINK','_LINK_') {
    if ([Environment]::GetEnvironmentVariable($key)) { throw "Ambient override: $key" }
}
$headers=(Resolve-Path -LiteralPath $InstalledHeaders).Path
$lib=(Get-Item -LiteralPath $ImportLibrary).FullName
$extra=(Resolve-Path -LiteralPath $ExtraRepository).Path
$pin='66eaaea4855a5c4bfa9365c650d0470ba542a6da'
if ((git -C $extra rev-parse HEAD) -cne $pin -or $LASTEXITCODE) { throw 'Use the specified opencv_extra revision.' }
$changes=@(git -C $extra status --porcelain -- testdata/dnn/llm/gpt2 testdata/dnn/llm/bert)
if ($LASTEXITCODE -or $changes.Count) { throw 'Tokenizer reference inputs must be clean.' }
$dlls=@($ProductDll|ForEach-Object {(Get-Item -LiteralPath $_).FullName})
if (!$dlls.Count -or @($dlls|Sort-Object -Unique).Count -ne $dlls.Count) { throw 'Expected distinct world DLL paths.' }
if ([IO.Path]::GetFileName($lib) -notmatch '^opencv_world[0-9]+\.lib$') { throw 'Use the matching Release opencv_world import library.' }
$work=$ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($WorkDirectory)
foreach ($dir in $extra,$package,$headers) {
    if ($work -ieq $dir -or $work.StartsWith($dir.TrimEnd('\')+'\',[StringComparison]::OrdinalIgnoreCase)) { throw 'Use a new private work directory outside the package, data and headers.' }
}
if (Test-Path -LiteralPath $work) { throw 'WorkDirectory must be new.' }
if (!(Test-Path -LiteralPath (Join-Path $headers 'opencv2\dnn\dnn.hpp'))) { throw 'Missing installed public DNN header.' }
foreach($dll in $dlls) {
    if ([IO.Path]::GetExtension($dll) -ine '.dll' -or [IO.Path]::GetFileNameWithoutExtension($dll) -ine [IO.Path]::GetFileNameWithoutExtension($lib)) { throw 'Import library and world DLL names differ.' }
    Assert-FixtureMachine $dll $tools.Architecture
}
$null=New-Item -ItemType Directory -Path $work
$models=Join-Path $extra 'testdata\dnn\llm'
$refs=Get-Content -Raw -Encoding utf8 -LiteralPath (Join-Path $models 'gpt2\gpt2_hf_tik_testdata.json')|ConvertFrom-Json -AsHashtable
$vocab=(Get-Content -Raw -Encoding utf8 -LiteralPath (Join-Path $models 'bert\tokenizer.json')|ConvertFrom-Json -AsHashtable).model.vocab
if (!$refs.samples.Count -or !$vocab.Count) { throw 'Missing GPT-2 goldens or BERT vocabulary.' }
$cases=[Collections.Generic.List[object]]::new()
foreach($sample in $refs.samples) {
    if (!$sample.Contains('text') -or !$sample.Contains('ids')) { throw 'Missing published GPT-2 reference fields.' }
    $cases.Add(@{family=0;text=$sample.text;ids=$sample.ids;decoded=$null})
}
foreach($sample in @(
    @{text=('CAF'+[char]0x00c9+' NA'+[char]0x00cf+'VE');words=@('cafe','naive')},
    @{text=('Cafe'+[char]0x0301+[char]9+'nai'+[char]0x0308+'ve');words=@('cafe','naive')},
    @{text=('HELLO'+[char]0x2003+'WORLD');words=@('hello','world')}
)) {
    $words=@('[CLS]')+$sample.words+@('[SEP]')
    $ids=@(foreach($token in $words){if(!$vocab.Contains($token)){throw "Missing BERT vocabulary entry: $token"};$vocab[$token]})
    $cases.Add(@{family=1;text=$sample.text;ids=$ids;decoded=($sample.words -join ' ')})
}
$utf8=[Text.UTF8Encoding]::new($false,$true)
function Write-Text([IO.BinaryWriter]$Writer,[string]$Value) {
    $bytes=$utf8.GetBytes($Value);$Writer.Write([uint32]$bytes.Length);$Writer.Write($bytes)
}
$inputPath=Join-Path $work inputs.bin
$expectedPath=Join-Path $work expected.bin
$writer=[IO.BinaryWriter]::new([IO.File]::Open($inputPath,[IO.FileMode]::CreateNew))
$oracle=[IO.BinaryWriter]::new([IO.File]::Open($expectedPath,[IO.FileMode]::CreateNew))
try {
    $writer.Write([uint32]0x31544b4f);$writer.Write([uint32]$cases.Count)
    $oracle.Write([uint32]$cases.Count)
    foreach($c in $cases) {
        $writer.Write([uint32]$c.family);Write-Text $writer $c.text
        $oracle.Write([uint32]$c.ids.Count);foreach($id in $c.ids){$oracle.Write([uint32]$id)}
        $hasDecode=$null -ne $c.decoded;$writer.Write([uint32]$hasDecode)
        if ($hasDecode) { Write-Text $oracle $c.decoded }
    }
} finally { $oracle.Dispose();$writer.Dispose() }
$rows=[Collections.Generic.List[object]]::new()
$meta=[ordered]@{status='incomplete';architecture=$tools.Architecture;extraCommit=$pin;gpt2Cases=$refs.samples.Count;bertCases=3
    inputSHA256=(Get-FileHash -LiteralPath $inputPath).Hash;expectedSHA256=(Get-FileHash -LiteralPath $expectedPath).Hash;librarySHA256=(Get-FileHash -LiteralPath $lib).Hash}
$old=$env:PATH
Push-Location -LiteralPath $work
try {
    & $tools.Compiler /nologo /std:c++17 /EHsc /MD /O2 ("/I"+$headers) (Join-Path $PSScriptRoot installed-tokenizer-check.cpp) $lib /Fe:check.exe /link /incremental:no *> compile.log
    if ($LASTEXITCODE) { throw "Installed tokenizer client build failed: $work\compile.log" }
    Assert-FixtureMachine (Join-Path $work check.exe) $tools.Architecture
    foreach($dll in $dlls) {
        $env:PATH=([IO.Path]::GetDirectoryName($dll))+';'+$old
        $log='check-'+$rows.Count+'.log'
        $actual=Join-Path $work ('actual-'+$rows.Count+'.bin')
        & .\check.exe $dll (Join-Path $models 'gpt2\config.json') (Join-Path $models 'bert\config.json') $inputPath $actual *> $log
        if ($LASTEXITCODE) { throw "Installed tokenizer check failed for $($dll): $work\$log" }
        $observed=(Get-FileHash -LiteralPath $actual).Hash
        $rows.Add([pscustomobject]@{dll=$dll;sha256=(Get-FileHash -LiteralPath $dll).Hash;logSHA256=(Get-FileHash -LiteralPath $log).Hash
            actualSHA256=$observed;matchesReference=$observed -ceq $meta.expectedSHA256})
    }
    $mismatches=@($rows|Where-Object {!$_.matchesReference})
    if ($mismatches.Count) { throw "Tokenizer reference mismatch in $($mismatches.Count) product(s); inspect expected.bin, actual-*.bin and run.json." }
    $meta.status='complete'
} finally {
    $env:PATH=$old;Pop-Location
    $meta.products=$rows.ToArray();$meta|ConvertTo-Json -Depth 4|Set-Content -LiteralPath (Join-Path $work run.json) -Encoding utf8
}
Get-Item -LiteralPath (Join-Path $work run.json)

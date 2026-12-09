#Requires -Version 7.2
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$PreparedDirectory,
    [Parameter(Mandatory)][string]$ResultsDirectory,
    [ValidateRange(2,20)][int]$Blocks=2
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$src=(Resolve-Path -LiteralPath $PreparedDirectory).Path
$out=$ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($ResultsDirectory)
if ((Test-Path -LiteralPath $out) -or $out.StartsWith($src.TrimEnd('\')+'\',[StringComparison]::OrdinalIgnoreCase) -or
    $out.StartsWith($PSScriptRoot.TrimEnd('\')+'\',[StringComparison]::OrdinalIgnoreCase)) { throw 'ResultsDirectory must be new and outside the input/package.' }
$manifest=Get-Content -Raw -Encoding utf8 -LiteralPath (Join-Path $src 'manifest.json') | ConvertFrom-Json -AsHashtable
if ($manifest.schema -ne 1 -or $manifest.stage -ne 'prepared-only' -or
    $manifest.opencv -ne '8b5e51541d6ae89aa8a122558d86cec67301eeca' -or
    $manifest.case -notin 'unicode','unicode-maps','onnx','tflite','broadcast','resize-block') { throw 'Unexpected prepared manifest.' }
$names=@('expected.bin'; foreach ($v in 'A','B') { foreach ($n in 'case.hpp','case.cpp','check.cpp','driver.hpp') { "$v/$n" } })
if ($manifest.files.Count -ne $names.Count) { throw 'Incorrect prepared file set.' }
foreach ($n in $names) {
    if (!$manifest.files.Contains($n) -or (Get-FileHash -LiteralPath (Join-Path $src $n)).Hash -ne $manifest.files[$n]) { throw "Prepared input mismatch: $n" }
}
$arch=[Runtime.InteropServices.RuntimeInformation]::OSArchitecture.ToString().ToLowerInvariant()
if (!$IsWindows -or $arch -notin 'x64','arm64' -or $env:VSCMD_ARG_HOST_ARCH -ne $arch -or $env:VSCMD_ARG_TGT_ARCH -ne $arch) {
    throw 'Use an initialized native x64/x64 or ARM64/ARM64 MSVC developer environment.'
}
foreach ($n in 'CL','_CL_','LINK','_LINK_') {
    if ([Environment]::GetEnvironmentVariable($n)) { throw "Unexpected option override: $n" }
}
if (Get-Process -Name cl,clang-cl,msbuild -ErrorAction SilentlyContinue) { throw 'Another build is active. Use an idle machine; do not terminate other users processes.' }
$cl=(Get-Command cl.exe -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
$link=(Get-Command link.exe -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
if ((Split-Path -Parent $cl) -ne (Split-Path -Parent $link)) { throw 'Compiler and linker are not from the same toolset directory.' }
$flags=@('/nologo','/c','/std:c++17','/MD','/O2','/Ob2','/Oi','/GR','/EHa','/fp:precise','/bigobj','/FS','/DNDEBUG')
if ($arch -eq 'arm64') { $flags+='/D_ARM64_DISTINCT_NEON_TYPES' }
$null=New-Item -ItemType Directory -Path $out
$rows=[Collections.Generic.List[object]]::new()
$meta=[ordered]@{status='incomplete'; started=[DateTimeOffset]::Now.ToString('o'); case=$manifest.case; opencv=$manifest.opencv
    sourceBlob=$manifest.blob; inputManifest=(Get-FileHash -LiteralPath (Join-Path $src 'manifest.json')).Hash
    architecture=$arch; host=$env:COMPUTERNAME; os=[Environment]::OSVersion.VersionString
    compiler=$cl; compilerVersion=(Get-Item -LiteralPath $cl).VersionInfo.FileVersion; compilerHash=(Get-FileHash -LiteralPath $cl).Hash
    linker=$link; linkerHash=(Get-FileHash -LiteralPath $link).Hash; flags=$flags; blocks=$Blocks}

function Invoke-Tool([string]$Exe,[string[]]$Arguments,[string]$Dir,[string]$Log) {
    $info=[Diagnostics.ProcessStartInfo]::new()
    $info.FileName=$Exe; $info.WorkingDirectory=$Dir; $info.UseShellExecute=$false
    $info.RedirectStandardOutput=$true; $info.RedirectStandardError=$true
    foreach ($arg in $Arguments) { $info.ArgumentList.Add($arg) }
    $process=[Diagnostics.Process]::new(); $process.StartInfo=$info
    try {
        $watch=[Diagnostics.Stopwatch]::StartNew()
        if (!$process.Start()) { throw "Cannot start $Exe." }
        $stdout=$process.StandardOutput.ReadToEndAsync(); $stderr=$process.StandardError.ReadToEndAsync()
        $process.WaitForExit(); $watch.Stop()
        [IO.File]::WriteAllText($Log,$stdout.GetAwaiter().GetResult()+$stderr.GetAwaiter().GetResult())
        if ($process.ExitCode -ne 0) { throw "$Exe failed ($($process.ExitCode)); see $Log" }
        $watch.Elapsed.TotalMilliseconds
    } finally { $process.Dispose() }
}
function Invoke-Trial($Variant,$Block,$Position,$Warmup) {
    $id=if ($Warmup) { "warmup-$Variant" } else { "block-$Block-position-$Position-$Variant" }
    $dir=Join-Path $out $id; $null=New-Item -ItemType Directory -Path $dir
    $file=Join-Path $src "$Variant\case.cpp"
    $elapsed=Invoke-Tool $cl ($flags+@('/Focase.obj',$file)) $dir (Join-Path $dir 'compile.log')
    $null=Invoke-Tool $link @('/NOLOGO','/INCREMENTAL:NO','/SUBSYSTEM:CONSOLE','/OUT:check.exe','case.obj',(Join-Path $out "check-$Variant.obj")) $dir (Join-Path $dir 'link.log')
    $actual=Join-Path $dir 'actual.bin'
    $null=Invoke-Tool (Join-Path $dir 'check.exe') @($actual) $dir (Join-Path $dir 'check.log')
    if ((Get-FileHash -LiteralPath $actual).Hash -ne $manifest.files['expected.bin']) { throw "Incorrect compiled output: $id" }
    if (!$Warmup) { $rows.Add([pscustomobject]@{Block=$Block; Position=$Position; Variant=$Variant; CompilerWallMs=$elapsed}) }
}
try {
    foreach ($v in 'A','B') {
        $null=Invoke-Tool $cl ($flags+@("/Focheck-$v.obj",(Join-Path $src "$v\check.cpp"))) $out (Join-Path $out "reader-$v.log")
    }
    foreach ($v in 'A','B') { Invoke-Trial $v 0 0 $true }
    for ($i=1; $i -le $Blocks; $i++) {
        $order=if ($i%2) { 'A','B','B','A' } else { 'B','A','A','B' }
        for ($j=0; $j -lt $order.Count; $j++) { Invoke-Trial $order[$j] $i ($j+1) $false }
    }
    $rows | Export-Csv -Encoding utf8 -LiteralPath (Join-Path $out 'trials.csv')
    $meta.status='complete'
} finally {
    $meta.finished=[DateTimeOffset]::Now.ToString('o')
    $meta | ConvertTo-Json -Depth 4 | Set-Content -Encoding utf8 -LiteralPath (Join-Path $out 'run.json')
}
Get-Item -LiteralPath (Join-Path $out 'trials.csv')

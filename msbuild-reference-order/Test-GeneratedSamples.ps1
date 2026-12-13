#Requires -Version 7.2
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$BuildDirectory,
    [Parameter(Mandatory)][string]$MSBuild,
    [Parameter(Mandatory)][string]$OutputDirectory,
    [ValidateSet('x64','ARM64')][string]$Architecture = 'x64'
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$build = (Resolve-Path -LiteralPath $BuildDirectory).Path
$samples = Join-Path $build 'samples'
$cache = Get-Content -LiteralPath (Join-Path $build 'CMakeCache.txt')
foreach ($required in 'BUILD_EXAMPLES:BOOL=ON','BUILD_opencv_world:BOOL=ON','BUILD_SHARED_LIBS:BOOL=ON') {
    if ($required -notin $cache) { throw "Required cache entry missing: $required" }
}
function Assert-NoWorld {
    $outputs = @(Get-ChildItem -LiteralPath $build -Recurse -File -Filter 'opencv_world*' |
        Where-Object Extension -in '.dll','.lib')
    if ($outputs.Count) { throw "Expected an unbuilt shared world library: $($outputs.FullName -join ', ')" }
}
Assert-NoWorld
if (Test-Path -LiteralPath $OutputDirectory) { throw 'Diagnostic output directory must be fresh.' }
$out = (New-Item $OutputDirectory -ItemType Directory).FullName
$projects = @(Get-ChildItem -LiteralPath $samples -Recurse -File -Filter 'example_*.vcxproj')
$report = foreach ($name in 'example_cpp_detect_blob','example_cpp_detect_mser') {
    $p = @($projects | Where-Object BaseName -eq $name)
    if ($p.Count -ne 1) { throw "Expected exactly one $name.vcxproj" }
    $p = $p[0]
    [xml]$xml = Get-Content -LiteralPath $p.FullName -Raw
    $refs = @($xml.SelectNodes("//*[local-name()='ProjectReference']/@Include") | ForEach-Object Value)
    if (!($refs | Where-Object { [IO.Path]::GetFileName($_) -eq 'opencv_world.vcxproj' })) {
        throw "$name has no direct world project reference"
    }
    $stem = $name.Substring('example_cpp_'.Length)
    $findObj = { @(Get-ChildItem -LiteralPath $p.DirectoryName -Filter "$stem.obj" -File -Recurse) }
    if (@(& $findObj).Count) { throw "$stem.obj already exists; choose a fresh configuration" }
    $log = Join-Path $out "$name.log"
    & $MSBuild $p.FullName /nologo /m:1 /nr:false /v:minimal /t:ClCompile /p:BuildProjectReferences=false /p:Configuration=Release "/p:Platform=$Architecture" *> $log
    if ($LASTEXITCODE) { throw "Compile failed for $name; see $log" }
    $obj = @(& $findObj)
    if ($obj.Count -ne 1 -or $obj[0].Length -le 0) { throw "Expected one new nonempty $stem.obj" }
    Assert-NoWorld
    [pscustomobject]@{ sample=$name; references=$refs; objectBytes=$obj[0].Length; objectSHA256=(Get-FileHash $obj[0].FullName).Hash }
}
$report | ConvertTo-Json -Depth 3 | Set-Content (Join-Path $out 'objects.json')
$report

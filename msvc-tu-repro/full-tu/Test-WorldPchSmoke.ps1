#Requires -Version 7.2
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$OpenCvRepository,
    [Parameter(Mandatory)][string]$WorkDirectory,
    [ValidateSet('x64','arm64')][string]$ExpectedArchitecture
)
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop'
Import-Module (Join-Path $PSScriptRoot '..\NativeToolchain.psm1')
$tools=Get-FixtureToolchain
$arch=$tools.Architecture
if ($ExpectedArchitecture -and $arch -ne $ExpectedArchitecture) { throw "Requested $ExpectedArchitecture smoke; running on $arch." }
$src=(Resolve-Path -LiteralPath $OpenCvRepository).Path
$pin='fed20f60e9b4953834ae35f9bf98325401c4d01b'
if ((git -C $src rev-parse HEAD) -cne $pin -or @(git -C $src status --porcelain).Count) { throw 'Use the clean pinned world-PCH candidate checkout.' }
$work=$ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($WorkDirectory)
foreach ($dir in $src,(Split-Path -Parent $PSScriptRoot)) {
    if ($work -ieq $dir -or $work.StartsWith($dir.TrimEnd('\')+'\',[StringComparison]::OrdinalIgnoreCase)) { throw 'Use a new work directory outside the package and checkout.' }
}
if (Test-Path -LiteralPath $work) { throw 'WorkDirectory must be new.' }
$null=New-Item -ItemType Directory -Path $work
$build=Join-Path $work build
$generator=switch ($env:VisualStudioVersion) { '17.0' {'Visual Studio 17 2022'} '18.0' {'Visual Studio 18 2026'} default { throw 'Use a VS 2022 or VS 2026 native developer shell.' } }
$cmake=(Get-Command cmake.exe -CommandType Application -ErrorAction Stop|Select-Object -First 1).Source
$msbuild=(Get-Command MSBuild.exe -CommandType Application -ErrorAction Stop|Select-Object -First 1).Source
$opts=@('-G',$generator,'-A',$arch,("-DCMAKE_GENERATOR_INSTANCE="+$env:VSINSTALLDIR.TrimEnd('\')),
    '-DCMAKE_CONFIGURATION_TYPES=Release','-DBUILD_LIST=core,imgproc,features,dnn,photo,stitching,world',
    '-DBUILD_opencv_world=ON','-DBUILD_SHARED_LIBS=ON','-DENABLE_PRECOMPILED_HEADERS=ON',
    '-DBUILD_EXAMPLES=OFF','-DBUILD_TESTS=OFF','-DBUILD_PERF_TESTS=OFF','-DBUILD_opencv_apps=OFF',
    '-DBUILD_JAVA=OFF','-DBUILD_opencv_python3=OFF','-DWITH_IPP=OFF','-DWITH_ITT=OFF',
    '-DWITH_KLEIDICV=OFF','-DWITH_OPENCL=OFF','-DWITH_FFMPEG=OFF')
& $cmake -S $src -B $build @opts *> (Join-Path $work configure.log)
if ($LASTEXITCODE) { Get-Content -LiteralPath (Join-Path $work configure.log) -Tail 16; throw 'PCH smoke configuration failed.' }
$dir=Join-Path $build 'modules\world'
$proj=Join-Path $dir 'opencv_world.vcxproj'
[xml]$xml=Get-Content -Raw -LiteralPath $proj
$helper=@($xml.SelectNodes("//*[local-name()='ClCompile' and @Include]")|Where-Object {$_.Include -match '(?i)[\\/]cmake_pch\.cxx$'})
if ($helper.Count -ne 1) { throw 'No unique generated world C++ PCH helper.' }
& $msbuild $proj /nologo /nr:false /m:1 '/t:CustomBuild;ClCompile' /p:Configuration=Release ("/p:Platform="+$arch) /p:BuildProjectReferences=false /p:MultiProcessorCompilation=false /p:UseMultiToolTask=false ("/p:CustomAfterMicrosoftCommonTargets="+(Join-Path $PSScriptRoot 'WorldPchSmoke.targets')) /v:minimal *> (Join-Path $work capture.log)
if ($LASTEXITCODE) { Get-Content -LiteralPath (Join-Path $work capture.log) -Tail 16; throw 'Native product command capture failed.' }
& (Join-Path $PSScriptRoot 'Measure-WorldPchBatch.ps1') -SourceDirectory $src -BuildDirectory $build -ExpectedCommit $pin -ResultsDirectory (Join-Path $work 'native-check') -SmokeOnly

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
if ($ExpectedArchitecture -and $ExpectedArchitecture -ne $arch) { throw "Expected $ExpectedArchitecture, found $arch." }
$src=(Resolve-Path -LiteralPath $OpenCvRepository).Path
$pin='8b5e51541d6ae89aa8a122558d86cec67301eeca'
if ((git -C $src rev-parse HEAD) -cne $pin -or @(git -C $src status --porcelain).Count) { throw 'Use the clean pinned public OpenCV checkout.' }
$work=$ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($WorkDirectory)
foreach ($dir in $src,(Split-Path -Parent $PSScriptRoot)) {
    if ($work -ieq $dir -or $work.StartsWith($dir.TrimEnd('\')+'\',[StringComparison]::OrdinalIgnoreCase)) { throw 'Use a new folder outside the package and checkout.' }
}
if (Test-Path -LiteralPath $work) { throw 'WorkDirectory must not already exist.' }
$null=New-Item -ItemType Directory -Path $work
$build=Join-Path $work build
$generator=switch ($env:VisualStudioVersion) { '17.0' {'Visual Studio 17 2022'} '18.0' {'Visual Studio 18 2026'} default { throw 'Use native VS 2022 or VS 2026 tools.' } }
$cmake=(Get-Command cmake.exe -CommandType Application -ErrorAction Stop|Select-Object -First 1).Source
$opts=@('-G',$generator,'-A',$arch,("-DCMAKE_GENERATOR_INSTANCE="+$env:VSINSTALLDIR.TrimEnd('\')),
    '-DCMAKE_CONFIGURATION_TYPES=Release','-DBUILD_LIST=imgcodecs','-DBUILD_PNG=ON','-DWITH_PNG=ON','-DWITH_SPNG=OFF',
    '-DBUILD_ZLIB=ON','-DBUILD_TESTS=OFF','-DBUILD_PERF_TESTS=OFF','-DBUILD_EXAMPLES=OFF',
    '-DBUILD_opencv_apps=OFF','-DBUILD_JAVA=OFF','-DBUILD_opencv_python3=OFF',
    '-DWITH_IPP=OFF','-DWITH_ITT=OFF','-DWITH_KLEIDICV=OFF','-DWITH_FFMPEG=OFF')
& $cmake -S $src -B $build @opts *> (Join-Path $work configure.log)
if ($LASTEXITCODE) { throw 'OpenCV configuration failed; inspect configure.log.' }
$dir=Join-Path $build '3rdparty\libpng'
[xml]$project=Get-Content -Raw -LiteralPath (Join-Path $dir libpng.vcxproj)
$inputs=@($project.SelectNodes("//*[local-name()='ClCompile' and @Include]")|ForEach-Object {[IO.Path]::GetFileNameWithoutExtension($_.Include)})
& $cmake --build $build --config Release --target libpng --parallel 2 *> (Join-Path $work build.log)
if ($LASTEXITCODE) { throw 'Native libpng build failed; inspect build.log.' }
$symbols=@{arm_init='png_init_filter_functions_neon'; filter_neon_intrinsics='png_read_filter_row_up_neon'; palette_neon_intrinsics='png_riffle_palette_neon'; pngread='png_read_info'}
$dumpbin=Join-Path (Split-Path -Parent $tools.Compiler) dumpbin.exe
foreach ($stem in $symbols.Keys) {
    $objects=@(Get-ChildItem -LiteralPath (Join-Path $dir 'libpng.dir\Release') -File -Recurse -Filter "$stem.obj")
    if ($arch -eq 'x64' -and $stem -ne 'pngread') {
        if ($inputs -contains $stem -or $objects.Count) { throw "Unexpected ARM source/object in x64 target: $stem" }
        continue
    }
    if ($inputs -notcontains $stem -or $objects.Count -ne 1) { throw "No unique native project input and object: $stem" }
    Assert-FixtureMachine $objects[0].FullName $arch -Coff
    $table=& $dumpbin /nologo /symbols $objects[0].FullName
    if ($LASTEXITCODE -or !($table -match ('\bSECT[0-9A-F]+\b.*\bExternal\s+\|\s+'+[regex]::Escape($symbols[$stem])+'\s*$'))) {
        throw "Native object does not define the expected public C function: $stem"
    }
}
Write-Host "Native $arch libpng project membership, machine types and function definitions passed (untimed)."

#Requires -Version 7.2
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop'

function Get-FixtureToolchain {
    $arch=[Runtime.InteropServices.RuntimeInformation]::OSArchitecture.ToString().ToLowerInvariant()
    if (!$IsWindows -or $arch -notin 'x64','arm64' -or
        $env:VSCMD_ARG_HOST_ARCH -ne $arch -or $env:VSCMD_ARG_TGT_ARCH -ne $arch -or !$env:VCToolsInstallDir) {
        throw "Use a native Windows x64/x64 or ARM64/ARM64 MSVC developer environment (OS: $arch)."
    }
    $bin=[IO.Path]::GetFullPath((Join-Path $env:VCToolsInstallDir "bin\Host$arch\$arch"))
    $tools=@{}
    foreach ($name in 'cl.exe','link.exe') {
        $resolved=(Get-Command $name -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
        $expected=Join-Path $bin $name
        if ($resolved -ine $expected) { throw "Expected $expected for native $arch; PATH selected $resolved." }
        $tools[$name]=$resolved
    }
    [pscustomobject]@{Architecture=$arch; Compiler=$tools['cl.exe']; Linker=$tools['link.exe']}
}

function Assert-FixtureImage([string]$Path, [ValidateSet('x64','arm64')][string]$Architecture) {
    $stream=[IO.File]::OpenRead($Path)
    try {
        $r=[IO.BinaryReader]::new($stream)
        try {
            if ($stream.Length -lt 64 -or $r.ReadUInt16() -ne 0x5a4d) { throw "Invalid PE image: $Path." }
            $stream.Position=0x3c
            $offset=$r.ReadUInt32()
            if ($offset -lt 64 -or $offset -gt $stream.Length-6) { throw "Invalid PE header offset: $Path." }
            $stream.Position=$offset
            if ($r.ReadUInt32() -ne 0x4550) { throw "Invalid PE signature: $Path." }
            $machine=$r.ReadUInt16()
        } finally { $r.Dispose() }
    } finally { $stream.Dispose() }
    $expected=if ($Architecture -eq 'arm64') { 0xaa64 } else { 0x8664 }
    if ($machine -ne $expected) { throw ('Expected native {0} PE, found 0x{1:X4}: {2}' -f $Architecture,$machine,$Path) }
}

Export-ModuleMember -Function Get-FixtureToolchain,Assert-FixtureImage

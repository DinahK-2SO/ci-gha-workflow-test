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
        Assert-FixtureMachine $resolved $arch
        $tools[$name]=$resolved
    }
    [pscustomobject]@{Architecture=$arch; Compiler=$tools['cl.exe']; Linker=$tools['link.exe']}
}

function Assert-FixtureMachine([string]$Path, [ValidateSet('x64','arm64')][string]$Architecture, [switch]$Coff) {
    $r=[IO.BinaryReader]::new([IO.File]::OpenRead($Path))
    try {
        $stream=$r.BaseStream
        if ($Coff) {
            if ($stream.Length -lt 20) { throw "Truncated COFF object: $Path." }
            $machine=$r.ReadUInt16()
            if ($machine -eq 0) {
                if ($stream.Length -lt 56 -or $r.ReadUInt16() -ne 0xffff -or $r.ReadUInt16() -ne 2) { throw "Not a COFF bigobj: $Path." }
                $machine=$r.ReadUInt16()
                $stream.Position=12
                if ([guid]::new($r.ReadBytes(16)) -ne [guid]'d1baa1c7-baee-4ba9-af20-faf66aa4dcb8') { throw "Invalid COFF bigobj signature: $Path." }
            }
        } else {
            if ($stream.Length -lt 64 -or $r.ReadUInt16() -ne 0x5a4d) { throw "Invalid PE image: $Path." }
            $stream.Position=0x3c
            $offset=$r.ReadUInt32()
            if ($offset -lt 64 -or $offset -gt $stream.Length-6) { throw "Invalid PE header offset: $Path." }
            $stream.Position=$offset
            if ($r.ReadUInt32() -ne 0x4550) { throw "Invalid PE signature: $Path." }
            $machine=$r.ReadUInt16()
        }
    } finally { $r.Dispose() }
    $expected=if ($Architecture -eq 'arm64') { 0xaa64 } else { 0x8664 }
    if ($machine -ne $expected) { throw ('Expected native {0}, found machine 0x{1:X4}: {2}' -f $Architecture,$machine,$Path) }
}

Export-ModuleMember -Function Get-FixtureToolchain,Assert-FixtureMachine

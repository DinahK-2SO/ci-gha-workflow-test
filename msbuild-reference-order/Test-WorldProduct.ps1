#Requires -Version 7.2
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Install,
    [Parameter(Mandatory)][string]$Model,
    [Parameter(Mandatory)][string]$Client,
    [switch]$Compile
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$expected = 'E2B357A4DEB97306CFD4CD378504BD1180F73FD66E93D3D1CC6121C533C4D91D'
if ((Get-FileHash -LiteralPath $Model).Hash -cne $expected) { throw 'Expected the pinned ONNX axis-0 L2 fixture' }
$dir = (Resolve-Path -LiteralPath $Install).Path
$dlls = @(Get-ChildItem -LiteralPath $dir -Recurse -File -Filter 'opencv_world520.dll')
if ($dlls.Count -ne 1) { throw 'Expected exactly one installed Release world DLL' }
if ($Compile) {
    if (Test-Path -LiteralPath $Client) { throw 'Compile once into a new client path' }
    $include = Join-Path $dir 'include'
    if (!(Test-Path (Join-Path $include 'opencv2\core.hpp'))) { throw 'Installed OpenCV headers missing' }
    $libs = @(Get-ChildItem -LiteralPath $dir -Recurse -File -Filter 'opencv_world520.lib')
    if ($libs.Count -ne 1) { throw 'Expected exactly one world import library' }
    $obj = [IO.Path]::ChangeExtension($Client,'.obj')
    if (Test-Path -LiteralPath $obj) { throw 'Client object path already exists' }
    & cl.exe /nologo /std:c++17 /EHsc /O2 /MD "/I$include" (Join-Path $PSScriptRoot 'world-product-check.cpp') "/Fo$obj" "/Fe$Client" /link $libs[0].FullName
    if ($LASTEXITCODE) { throw 'Fixed product client compilation failed' }
}
$clientPath = (Resolve-Path -LiteralPath $Client).Path
$modelPath = (Resolve-Path -LiteralPath $Model).Path
$old = $env:PATH
try {
    $env:PATH = "$($dlls[0].Directory.FullName);$old"
    & $clientPath $modelPath $dlls[0].FullName | Out-Host
    if ($LASTEXITCODE) { throw 'Product check failed' }
} finally { $env:PATH = $old }
[pscustomobject]@{ clientSHA256=(Get-FileHash $clientPath).Hash; worldSHA256=(Get-FileHash $dlls[0].FullName).Hash; modelSHA256=$expected; matched=$true }

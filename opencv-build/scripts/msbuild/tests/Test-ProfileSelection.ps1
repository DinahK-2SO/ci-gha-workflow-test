#Requires -Version 7.0
param([Parameter(Mandatory)][string]$SourceRoot, [Parameter(Mandatory)][string]$WorkRoot)
$ErrorActionPreference='Stop'
Set-StrictMode -Version Latest
if (Test-Path -LiteralPath $WorkRoot) { throw 'Preserve prior profile-selection fixtures.' }
New-Item -ItemType Directory -Path $WorkRoot | Out-Null
Import-Module (Join-Path $SourceRoot 'HandoffSupport.psm1')
Import-Module (Join-Path $SourceRoot 'ComparisonSupport.psm1')
Import-Module (Join-Path $SourceRoot 'BootstrapSupport.psm1')

function Assert-Rejected([scriptblock]$Action,[string]$Message) {
    try { $null=& $Action } catch {
        if ($_.Exception.Message -notlike $Message) { throw }
        return
    }
    throw "Expected rejection: $Message"
}
Push-Location $WorkRoot
try {
    $ippe=Assert-ComparisonSourceTree $SourceRoot -ProfilePath '.\profile-ippe.json'
    $casePath=Resolve-ComparisonSourceJson $SourceRoot $ippe.comparison_file
    $cases=(Read-ComparisonConfig $casePath).cases
    if ($cases.Count -ne 2 -or $cases[0].'opencv-commit' -ceq $cases[1].'opencv-commit' -or
        $cases[0].'ci-gha-commit' -cne $cases[1].'ci-gha-commit' -or $cases[1].label -cne 'ippe-cached-rows') {
        throw 'IPPE profile did not select the source-only comparison.'
    }
    Assert-Rejected {Resolve-ComparisonSourceJson $SourceRoot '..\outside.json'} '*outside the package*'
    Assert-Rejected {Resolve-ComparisonSourceJson $SourceRoot $casePath} '*package-relative*'
    Assert-Rejected {Resolve-ComparisonSourceJson $SourceRoot 'absent-fixture.json'} '*Missing package JSON*'
} finally { Pop-Location }

$selection='{"smoke_cases":[{"projects":["opencv_test_sample"],"tests":["Suite.example"]}]}' | ConvertFrom-Json
$resolved=@(Resolve-HandoffSmokeCases $selection -AvailableProjects @('opencv_test_sample'))
if ($resolved.Count -ne 1 -or $resolved[0].binary -cne 'opencv_test_sample.exe' -or $resolved[0].tests[0] -cne 'Suite.example') {
    throw 'A custom test outside the shipped presets did not resolve.'
}
Assert-Rejected {Resolve-HandoffSmokeCases $selection -AvailableProjects @('opencv_test_other')} '*No configured test project*'
foreach ($invalid in @('["Suite.*"]','["Suite.a:Suite.b"]','["Suite.a","Suite.a"]')) {
    $selection.smoke_cases[0].tests=ConvertFrom-Json -InputObject $invalid -NoEnumerate
    Assert-Rejected {Resolve-HandoffSmokeCases $selection} '*unique, exact GoogleTest case name*'
}
$selection.smoke_cases[0].tests=@()
Assert-Rejected {Resolve-HandoffSmokeCases $selection} '*non-empty projects and tests arrays*'
[ordered]@{test='package-relative-profiles-select-cases-and-validate-exact-tests';passed=$true}

# Stop just after the real bootstrap writes its payload; the fixture needs no tools or network.
& (Get-Module BootstrapSupport) {
    param($SourceRoot,$WorkRoot)
    function Find-HandoffToolchain { @{architecture='x64'} }
    function Receive-ComparisonDependency { throw 'Fixture stopped before dependency acquisition.' }
    $saved=$env:LOCALAPPDATA
    try {
        $env:LOCALAPPDATA=$WorkRoot
        $null=New-ComparisonBootstrap -SourceRoot $SourceRoot -ProfilePath 'profile-ippe.json'
        throw 'Bootstrap fixture unexpectedly reached the end.'
    } catch { if ($_.Exception.Message -cne 'Fixture stopped before dependency acquisition.') { throw } }
    finally { $env:LOCALAPPDATA=$saved }
} $SourceRoot $WorkRoot
$folder=Get-ChildItem -LiteralPath (Join-Path $WorkRoot 'opencv-build-test\runs') -Directory -Filter 'bootstrap-*'
$frozen=Get-Content -LiteralPath (Join-Path $folder.FullName 'comparison\payload\profile.json') -Raw | ConvertFrom-Json
if ($frozen.profile_id -cne $ippe.profile_id -or $frozen.architecture -cne 'x64' -or
    ($frozen.smoke_cases | ConvertTo-Json -Depth 6) -cne ($ippe.smoke_cases | ConvertTo-Json -Depth 6) -or
    (Get-FileHash (Join-Path $folder.FullName 'comparison\comparison.json')).Hash -cne (Get-FileHash $casePath).Hash) {
    throw 'Bootstrap did not preserve the requested profile and effective case list.'
}
[ordered]@{test='bootstrap-copies-selected-profile-and-case-list-into-canonical-payload';passed=$true}

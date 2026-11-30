#Requires -Version 7.0
[CmdletBinding()]
param(
    [string]$ConfigPath,
    [string]$WorkParent,
    [string]$CacheRoot,
    [ValidateSet('https','ssh')][string]$SourceTransport='https',
    [switch]$Check,
    [switch]$PrepareOnly,
    [switch]$RepoIntegrityChecks,
    [Parameter(DontShow)][switch]$NestedInvocation,
    [ValidateNotNullOrEmpty()][string]$ProfilePath='profile.json',
    [ValidateNotNullOrEmpty()][string]$SingleFileRepo
)
$ErrorActionPreference='Stop'
Set-StrictMode -Version Latest
$skipIntegrityChecks=-not $RepoIntegrityChecks
if (-not $NestedInvocation) {
    Write-Host "Comparison started: $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss zzz')"
}
try {
if ($SingleFileRepo -and ($PrepareOnly -or $CacheRoot -or $PSBoundParameters.ContainsKey('SourceTransport'))) {
    throw 'Single-file mode uses a local checkout. Use -Check for preflight; -PrepareOnly, -CacheRoot and -SourceTransport are full-build options.'
}
if (-not $SingleFileRepo -and ('OpenCvBoundedProcess' -as [type])) {
    $childArguments=@('-NoLogo','-NoProfile','-NonInteractive','-File',$PSCommandPath,'-NestedInvocation')
    if ($PSBoundParameters.ContainsKey('ProfilePath')) { $childArguments+=@('-ProfilePath',$ProfilePath) }
    foreach ($name in @('ConfigPath','WorkParent','CacheRoot','SourceTransport')) {
        $value=Get-Variable -Name $name -ValueOnly
        if ($value) { $childArguments+=@("-$name",$value) }
    }
    if ($Check) { $childArguments+='-Check' }
    if ($PrepareOnly) { $childArguments+='-PrepareOnly' }
    $childArguments+="-RepoIntegrityChecks:$([bool]$RepoIntegrityChecks)"
    Write-Host 'Starting a fresh PowerShell process to avoid reusing an already loaded runtime helper.'
    & ([Environment]::ProcessPath) @childArguments
    if ($LASTEXITCODE -ne 0) { throw "Comparison child process failed (exit $LASTEXITCODE). See the reported receipt/log paths." }
    return
}
$payload=Join-Path $PSScriptRoot 'payload'
if (-not (Test-Path -LiteralPath $payload)) {
    foreach ($name in @('HandoffSupport.psm1','ComparisonSupport.psm1','BootstrapSupport.psm1')) {
        if (-not (Test-Path -LiteralPath (Join-Path $PSScriptRoot $name) -PathType Leaf)) {
            throw "Missing runtime payload and source bootstrap file: $name. Restore the complete handoff source folder or a complete assembled comparison folder."
        }
        Import-Module (Join-Path $PSScriptRoot $name) -Force
    }
    if ($Check -or $SingleFileRepo) {
        $profile=Assert-ComparisonSourceTree $PSScriptRoot -ProfilePath $ProfilePath -SkipIntegrityChecks:$SkipIntegrityChecks
        if (-not $ConfigPath) { $ConfigPath=Resolve-ComparisonSourceJson $PSScriptRoot $profile.comparison_file }
        $config=Read-ComparisonConfig $ConfigPath $WorkParent $CacheRoot $SourceTransport
        $parent=Resolve-ComparisonWorkParent $config $PSScriptRoot
        if ($SingleFileRepo) {
            if (-not $profile.PSObject.Properties['single_translation_unit']) { throw 'Choose a profile with single_translation_unit, such as profile-ippe.json.' }
            $python=(Get-Command python -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
            $out=Join-Path $parent ('single-tu-'+[guid]::NewGuid().ToString('N').Substring(0,12))
            $arguments=@('-B',(Join-Path $PSScriptRoot 'single-tu\measure.py'),
                '--repo',(Get-Item -LiteralPath $SingleFileRepo).FullName,'--out',$out,
                '--profile',(Resolve-ComparisonSourceJson $PSScriptRoot $ProfilePath),'--config',(Get-Item -LiteralPath $ConfigPath).FullName)
            if ($Check) { $arguments+='--check' } else { Write-Host "Single-file run: $out" }
            & $python @arguments
            if ($LASTEXITCODE -ne 0) { throw "Single-file comparison failed (exit $LASTEXITCODE)." }
            return
        }
        $tools=Find-HandoffToolchain
        $cacheRoot=Resolve-ComparisonCacheRoot $config $PSScriptRoot
        Write-Output "Profile: $ProfilePath; cases: $($config.cases.label -join ', '); selected C++ checks per case: $(@($profile.smoke_cases | ForEach-Object { $_.tests }).Count)."
        Write-Output "Validated source inputs/config/toolchain only for native $($tools.architecture) (PowerShell process: $($tools.process_architecture); skip_integrity_checks=$([bool]$SkipIntegrityChecks)). Payload is absent; normal invocation will reuse cached dependencies, download missing archives and retrieve exact sources. Cache: $cacheRoot. Cache contents/network access are not checked; no downloads or builds started."
        return
    }
    $folder=New-ComparisonBootstrap $PSScriptRoot $ConfigPath $WorkParent $CacheRoot $SourceTransport `
        -ProfilePath $ProfilePath -SkipIntegrityChecks:$SkipIntegrityChecks
    $arguments=@('-SourceTransport',$SourceTransport,'-NestedInvocation',
        "-RepoIntegrityChecks:$([bool]$RepoIntegrityChecks)")
    if ($WorkParent) { $arguments+=@('-WorkParent',$WorkParent) }
    if ($CacheRoot) { $arguments+=@('-CacheRoot',$CacheRoot) }
    if ($PrepareOnly) { $arguments+='-PrepareOnly' }
    Invoke-ComparisonScript (Join-Path $folder 'Run-Comparison.ps1') $arguments
    return
}
if ($SingleFileRepo) { throw 'Run -SingleFileRepo from the source opencv-build folder, not an assembled full-build payload.' }
if ($PSBoundParameters.ContainsKey('ProfilePath')) { throw 'This assembled folder already contains a frozen payload/profile.json. Select -ProfilePath from the source opencv-build folder.' }
if (-not $ConfigPath) { $ConfigPath=Join-Path $PSScriptRoot 'comparison.json' }
foreach ($name in @('HandoffSupport.psm1','package-manifest.json','comparison-launchers.json')) {
    if (-not (Test-Path -LiteralPath (Join-Path $payload $name) -PathType Leaf)) {
        throw "Incomplete runtime payload: $name. Preserve this failed folder; use a clean checkout or a complete assembled folder. Automatic replacement is disabled."
    }
}
Import-Module (Join-Path $payload 'HandoffSupport.psm1') -Force
$manifest=Assert-HandoffPackage $payload -SkipIntegrityChecks:$SkipIntegrityChecks
$launchers=Get-Content -LiteralPath (Join-Path $payload 'comparison-launchers.json') -Raw | ConvertFrom-Json
foreach ($file in $launchers) {
    if ($file.name -cnotin @('Run-Comparison.ps1','ComparisonSupport.psm1') -or
        (-not $SkipIntegrityChecks -and
            (Get-FileHash -LiteralPath (Join-Path $PSScriptRoot $file.name)).Hash -cne $file.sha256)) {
        throw 'Comparison launcher differs from the frozen payload.'
    }
}
Import-Module (Join-Path $PSScriptRoot 'ComparisonSupport.psm1') -Force
$config=Read-ComparisonConfig $ConfigPath $WorkParent $CacheRoot $SourceTransport
$parent=Resolve-ComparisonWorkParent $config $PSScriptRoot
$profile=Get-Content -LiteralPath (Join-Path $payload 'profile.json') -Raw | ConvertFrom-Json
Assert-HandoffProfile $profile $manifest
$tools=Find-HandoffToolchain -Architecture $profile.architecture
if ($Check) {
    Write-Output "Validated config/payload/toolchain (skip_integrity_checks=$([bool]$SkipIntegrityChecks)). $($config.cases.Count) independent source cases; no work started."
    return
}
New-Item -ItemType Directory -Path $parent -Force | Out-Null
$root=Join-Path $parent ('run-'+[guid]::NewGuid().ToString('N').Substring(0,12))
$lock=[IO.File]::Open((Join-Path $parent 'comparison.lock'),
    [IO.FileMode]::OpenOrCreate,[IO.FileAccess]::ReadWrite,[IO.FileShare]::None)
$record=[ordered]@{
    started_at=(Get-Date).ToString('o'); status='preparing'; work_root=$root
    architecture=$profile.architecture;installed_tools=$tools;profile_id=$profile.profile_id
    config_sha256=$null
    seed_manifest_sha256=(Get-FileHash -LiteralPath (Join-Path $payload 'package-manifest.json')).Hash
    build_budget_seconds=1800*$config.cases.Count; consumed_outer_build_seconds=0
    source_transport=$config.source_transport
    skip_integrity_checks=[bool]$SkipIntegrityChecks
    performance_eligible=$false; timing_use='diagnostic_only'; automatic_retries=$false
    detailed_interference_capture='Not enabled; the earlier ABC observer gaps are not repaired by this launcher.'
    cases=@($config.cases | ForEach-Object {
        [ordered]@{label=$_.label;selection=$_;condition='baseline';protocol=$null;export=$null;status='not_started'}
    })
}
$summary=Join-Path $root 'summary.json'
$oldPrompt=$env:GIT_TERMINAL_PROMPT
try {
    New-Item -ItemType Directory -Path $root | Out-Null
    $frozenConfig=Join-Path $root 'comparison.json'
    Write-ComparisonJson $config.cases $frozenConfig
    $record.config_sha256=(Get-FileHash -LiteralPath $frozenConfig).Hash
    Write-ComparisonJson $record $summary
    Write-Output "Comparison run: $root"
    Write-Host "Repository integrity checks: $([bool]$RepoIntegrityChecks). Build correctness and result validation remain enabled."
    $env:GIT_TERMINAL_PROMPT='0'
    $package=Join-Path $root 'package'
    Invoke-ComparisonStage '[Setup] Copy run package' {
        Copy-Item -LiteralPath $payload -Destination $package -Recurse
    } $summary
    if (-not $SkipIntegrityChecks) {
        Invoke-ComparisonStage '[Setup] Verify run package' {
            $null=Assert-HandoffPackage $package
        } $summary
    }
    Add-Type -TypeDefinition (Get-Content -LiteralPath (Join-Path $package 'scripts\msbuild\BoundedProcess.cs') -Raw)
    $entries=@(New-ComparisonSources $config $package $root -SkipIntegrityChecks:$SkipIntegrityChecks)
    $results=Join-Path $root 'results'
    New-Item -ItemType Directory -Path $results | Out-Null
    for ($index=0; $index -lt $entries.Count; $index++) {
        $entry=$entries[$index]
        $label=$config.cases[$index].label
        $caseRoot=Join-Path $results ("{0:d2}-{1}" -f ($index+1),$label)
        New-Item -ItemType Directory -Path $caseRoot | Out-Null
        $casePackage=Join-Path $caseRoot 'package'
        $stage="[$label $($index+1)/$($entries.Count)]"
        Invoke-ComparisonStage "$stage Prepare isolated package" {
            New-ComparisonCasePackage $package $entry $casePackage -SkipIntegrityChecks:$SkipIntegrityChecks
        } $summary
        $study=Join-Path $root "s$($index+1)"
        Invoke-ComparisonScript (Join-Path $casePackage 'Start-Study.ps1') @(
            '-Action','Prepare','-WorkRoot',$study,'-ConfirmLocalExecution',
            "-SkipIntegrityChecks:$([bool]$SkipIntegrityChecks)") `
            "$stage Restore sources and configure build" (Join-Path $caseRoot 'prepare.log')
        $prepared=Get-Content -LiteralPath (Join-Path $study 'preparation.json') -Raw | ConvertFrom-Json
        $scripts=Join-Path $prepared.local_package 'scripts\msbuild'
        $record.cases[$index].protocol=$prepared.protocol
        $record.cases[$index].export=Join-Path $caseRoot 'export'
        Write-ComparisonJson $record $summary
        if (-not $PrepareOnly) {
            $record.status='running'
            Invoke-ComparisonCases @($record.cases[$index]) $scripts $record $summary
        }
    }
    $casesFile=Join-Path $results 'cases.json'
    Write-ComparisonJson ([ordered]@{cases=$record.cases;build_budget_seconds=$record.build_budget_seconds}) $casesFile
    if ($PrepareOnly) {
        $record.status='prepared_only_no_native_builds'
    } else {
        Invoke-ComparisonScript (Join-Path $scripts 'Test-CiFunctionalPair.ps1') @(
            '-CasesFile',$casesFile,'-OutputPath',(Join-Path $results 'functional-summary.json')) `
            '[Results] Validate all cases' (Join-Path $results 'validation.log')
        Write-ComparisonResults (Join-Path $results 'functional-summary.json') $record.cases
        $record.status='configured_comparison_passed'
    }
} catch {
    $record.status='failed'
    $record.error=$_.Exception.Message
    throw
} finally {
    $env:GIT_TERMINAL_PROMPT=$oldPrompt
    $lock.Dispose()
    if (Test-Path -LiteralPath $root) {
        if ($record.status -in @('preparing','running')) {
            $record.status='interrupted'
            $record.error='Comparison interrupted before completion.'
        }
        $record.finished_at=(Get-Date).ToString('o')
        Write-ComparisonJson $record $summary
        Write-Host "Run status: $($record.status). Summary: $summary"
    }
}
} finally {
    if (-not $NestedInvocation) {
        Write-Host "Comparison finished: $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss zzz')"
    }
}

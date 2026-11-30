#Requires -Version 7.0
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$WorkRoot,
    [Parameter(Mandatory)][string]$OutputPath,
    [string]$PipPython
)

$ErrorActionPreference='Stop'
Set-StrictMode -Version Latest
Import-Module (Join-Path $PSScriptRoot 'HandoffSupport.psm1') -Force
Import-Module (Join-Path $PSScriptRoot 'ComparisonSupport.psm1') -Force
Import-Module (Join-Path $PSScriptRoot 'BootstrapSupport.psm1') -Force
Import-Module (Join-Path $PSScriptRoot 'scripts\msbuild\NativeArchitecture.psm1') -Force
if ((Test-Path -LiteralPath $WorkRoot) -or (Test-Path -LiteralPath $OutputPath)) {
    throw 'Guard-test paths already exist.'
}
$root=Assert-LocalStudyPath $WorkRoot $PSScriptRoot
New-Item -ItemType Directory -Path $root,(Split-Path $OutputPath) -Force | Out-Null
$checks=@()
foreach ($path in @('\\not-a-real-server\not-a-share\work','.\relative-work',[IO.Path]::GetPathRoot($root),(Join-Path $root 'work'))) {
    $rejected=$false
    try { $null=Assert-LocalStudyPath $path $root } catch { $rejected=$true; $message=$_.Exception.Message }
    if (-not $rejected) { throw "Unsafe work path was accepted: $path" }
    $checks += [ordered]@{test='unsafe-output-path';input=$path;rejected=$true;error=$message}
}
$payload=Join-Path $root 'payload.txt'
'known payload' | Set-Content -LiteralPath $payload -Encoding utf8
$manifest=[ordered]@{schema_version=1;package_kind='local-functional-handoff';files=@(Get-PackageInventory $root)}
$manifest | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $root 'package-manifest.json') -Encoding utf8
$null=Assert-HandoffPackage $root
$checks += [ordered]@{test='untampered-package';passed=$true}
'changed payload' | Set-Content -LiteralPath $payload -Encoding utf8
$null=Assert-HandoffPackage $root -SkipIntegrityChecks
$checks += [ordered]@{test='trusted-package-skips-payload-digest-comparison';passed=$true}
$rejected=$false
try { $null=Assert-HandoffPackage $root } catch { $rejected=$true; $message=$_.Exception.Message }
if (-not $rejected) { throw 'A modified package payload was accepted.' }
$checks += [ordered]@{test='modified-payload';rejected=$true;error=$message}
'known payload' | Set-Content -LiteralPath $payload -Encoding utf8
'unexpected' | Set-Content -LiteralPath (Join-Path $root 'extra.txt') -Encoding utf8
$rejected=$false
try { $null=Assert-HandoffPackage $root } catch { $rejected=$true; $message=$_.Exception.Message }
if (-not $rejected) { throw 'An unexpected package file was accepted.' }
$checks += [ordered]@{test='unexpected-file';rejected=$true;error=$message}
$manifest.schema_version=99
$manifest | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $root 'package-manifest.json') -Encoding utf8
$rejected=$false
try { $null=Assert-HandoffPackage $root -SkipIntegrityChecks } catch {
    if ($_.Exception.Message -cne 'Unsupported handoff package manifest.') { throw }
    $rejected=$true
}
if (-not $rejected) { throw 'Trusted-input mode accepted an unsupported package schema.' }
$manifest.schema_version=1
$manifest | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $root 'package-manifest.json') -Encoding utf8
$checks += [ordered]@{test='trusted-package-retains-schema-check';passed=$true}
$checks += @(& (Get-Module BootstrapSupport) {
    param($Root)
    $cache=Join-Path $Root 'trusted-dependency-cache'
    $entry=[pscustomobject]@{filename='fixture.zip';algorithm='SHA256';hash=('0'*64)}
    $directory=Join-Path $cache "sha256\$($entry.hash)"
    New-Item -ItemType Directory -Path $directory | Out-Null
    'trusted cached bytes' | Set-Content -LiteralPath (Join-Path $directory $entry.filename)
    $trusted=Join-Path $Root 'trusted-dependency'
    $strict=Join-Path $Root 'strict-dependency'
    New-Item -ItemType Directory -Path $trusted,$strict | Out-Null
    $result=Receive-ComparisonDependency $entry $trusted $cache '' -SkipIntegrityChecks
    if ($result.cache_status -cne 'hit' -or
        (Get-Content -LiteralPath $result.path -Raw).Trim() -cne 'trusted cached bytes') {
        throw 'Trusted dependency cache hit was not copied unchanged.'
    }
    $rejected=$false
    try { $null=Receive-ComparisonDependency $entry $strict $cache '' -SkipIntegrityChecks:$false } catch {
        if ($_.Exception.Message -notlike 'Cached dependency checksum mismatch:*') { throw }
        $rejected=$true
    }
    if (-not $rejected) { throw 'Explicit strict mode did not restore cached dependency checks.' }
    [ordered]@{test='trusted-dependency-hit-and-explicit-strict-rejection';passed=$true}
} $root)
$profile=Get-Content -LiteralPath (Join-Path $PSScriptRoot 'profile.json') -Raw | ConvertFrom-Json
$identity=[ordered]@{
    profile_id=$profile.profile_id
    comparison_axis=$profile.comparison_axis
    review_commit=$profile.ci_dev.commit
    opencv_commit=$profile.opencv.commit
}
Assert-HandoffProfile $profile $identity
$checks += [ordered]@{test='matching-fixed-profile';passed=$true}
if ($profile.PSObject.Properties['compiler_budget_policy']) {
    $probe=@(& pwsh -NoLogo -NoProfile -NonInteractive -Command '[Environment]::ProcessPath; [Environment]::ProcessorCount')
    if ($LASTEXITCODE -ne 0 -or $probe.Count -ne 2 -or $probe[1] -notmatch '^[1-9][0-9]*$') {
        throw 'PowerShell runtime identity/processor-count discovery failed.'
    }
    $hash=(Get-FileHash -LiteralPath $probe[0]).Hash
    $checks += [ordered]@{test='hashable-powershell-runtime-not-alias-list';passed=$true;path=$probe[0];sha256=$hash;count=[int]$probe[1]}
}
$legacy=$profile | ConvertTo-Json -Depth 5 | ConvertFrom-Json
$legacy.conditions=@('baseline','shared')
$floating=$profile | ConvertTo-Json -Depth 5 | ConvertFrom-Json
$floating.ci_dev.commit='main'
$identical=$profile | ConvertTo-Json -Depth 5 | ConvertFrom-Json
$identical.ci_dev.commit=$profile.ci_baseline.commit
$noHeadroom=$profile | ConvertTo-Json -Depth 5 | ConvertFrom-Json
$noHeadroom.minimum_free_memory_gib=0
$mismatch=$identity | ConvertTo-Json | ConvertFrom-Json
$mismatch.review_commit='f'*40
foreach ($case in @(
    @{name='invalid-memory-headroom';profile=$noHeadroom;manifest=$identity;error='*positive integer in GiB*'},
    @{name='legacy-profile';profile=$legacy;manifest=$identity;error='*baseline/fixed*'},
    @{name='floating-commit';profile=$floating;manifest=$identity;error='*full fixed commit SHA*'},
    @{name='identical-commits';profile=$identical;manifest=$identity;error='*commits must differ*'},
    @{name='manifest-profile-mismatch';profile=$profile;manifest=$mismatch;error='*identities differ*'}
)) {
    $rejected=$false
    try { Assert-HandoffProfile $case.profile $case.manifest } catch {
        if ($_.Exception.Message -notlike $case.error) { throw }
        $rejected=$true
        $message=$_.Exception.Message
    }
    if (-not $rejected) { throw "Invalid package identity was accepted: $($case.name)" }
    $checks += [ordered]@{test=$case.name;rejected=$true;error=$message}
}
$config=Read-ComparisonConfig (Join-Path $PSScriptRoot 'comparison.json')
$savedLocalAppData=$env:LOCALAPPDATA
try {
    $env:LOCALAPPDATA=Join-Path $root 'current-user-data'
    $config.work_parent=$null
    $config.cache_root=$null
    $work=Resolve-ComparisonWorkParent $config $PSScriptRoot
    $cache=Resolve-ComparisonCacheRoot $config $PSScriptRoot
    if ($work -cne (Join-Path $env:LOCALAPPDATA 'opencv-build-test\runs') -or
        $cache -cne (Join-Path $env:LOCALAPPDATA 'opencv-build-test\cache') -or
        (Test-Path -LiteralPath $env:LOCALAPPDATA)) {
        throw 'Portable default path resolution is incorrect or wrote state.'
    }
    $env:LOCALAPPDATA=$null
    $rejected=$false
    try { $null=Resolve-ComparisonWorkParent $config $PSScriptRoot } catch {
        if ($_.Exception.Message -notlike 'LOCALAPPDATA is unavailable*') { throw }
        $rejected=$true
    }
    if (-not $rejected) { throw 'Missing user-data directory silently selected another path.' }
    $config.work_parent=Join-Path $root 'explicit-work'
    if ((Resolve-ComparisonWorkParent $config $PSScriptRoot) -cne $config.work_parent) {
        throw 'Explicit work-parent override was ignored.'
    }
} finally { $env:LOCALAPPDATA=$savedLocalAppData }
$checks += [ordered]@{test='portable-work-and-cache-paths';passed=$true}
$checks += @(& (Join-Path $PSScriptRoot 'scripts\msbuild\tests\Test-ProfileSelection.ps1') `
    -SourceRoot $PSScriptRoot -WorkRoot (Join-Path $root 'profile-selection'))
$checks += @(& (Join-Path $PSScriptRoot 'scripts\msbuild\tests\Test-GitSourceCache.ps1') `
    -SourceRoot $PSScriptRoot -WorkRoot (Join-Path $root 'git-source-cache'))
$checks += @(& (Join-Path $PSScriptRoot 'scripts\msbuild\tests\Test-ComparisonSelections.ps1') `
    -SourceRoot $PSScriptRoot -WorkRoot (Join-Path $root 'source-selections'))
$checks += @(& (Join-Path $PSScriptRoot 'scripts\msbuild\tests\Test-IndependentResults.ps1') `
    -SourceRoot $PSScriptRoot -WorkRoot (Join-Path $root 'independent-results'))
$checks += @(& (Join-Path $PSScriptRoot 'scripts\msbuild\tests\Test-HostState.ps1') `
    -SourceRoot $PSScriptRoot)
$checks += @(& (Join-Path $PSScriptRoot 'scripts\msbuild\tests\Test-ComparisonProgress.ps1') `
    -SourceRoot $PSScriptRoot -WorkRoot (Join-Path $root 'progress') -Python $PipPython)

$buildPaths=Join-Path $root 'build-paths'
New-Item -ItemType Directory -Path $buildPaths | Out-Null
'' | Set-Content -LiteralPath (Join-Path $buildPaths 'short.vcxproj')
$pathCheck=Assert-NativeBuildPaths $buildPaths
if ($pathCheck.length -ge 260) { throw 'The short MSBuild fixture unexpectedly exceeds the path limit.' }
# The guard checks a path containing the project stem twice. Exceed the
# threshold even when the caller deliberately uses a very short work root.
$longName=('p' * 128)+'.vcxproj'
'' | Set-Content -LiteralPath (Join-Path $buildPaths $longName)
$rejected=$false
try { $null=Assert-NativeBuildPaths $buildPaths } catch {
    if ($_.Exception.Message -notlike 'MSBuild intermediate path exceeds*shorter -WorkParent*') { throw }
    $rejected=$true
}
if (-not $rejected) { throw 'An overlong generated MSBuild intermediate path was accepted.' }
$checks += [ordered]@{test='msbuild-intermediate-path-limit-before-clean-or-build';passed=$true}

if ($PipPython) {
    & $PipPython -B -m unittest discover -s (Join-Path $PSScriptRoot 'scripts\msbuild\tests') -p 'test_*.py'
    if ($LASTEXITCODE -ne 0) { throw 'Local CMake measurement-adapter tests failed.' }
    $pipChecks=@(& (Get-Module BootstrapSupport) {
        param($Root,$Python)
        $saved=@{}
        foreach ($variable in Get-ChildItem Env: | Where-Object { $_.Name -like 'PIP_*' -or $_.Name -eq 'VIRTUAL_ENV' }) {
            $saved[$variable.Name]=$variable.Value
            [Environment]::SetEnvironmentVariable($variable.Name,$null,'Process')
        }
        try {
            $feed=Join-Path $Root 'pip-feed'
            $empty=Join-Path $Root 'empty-feed'
            New-Item -ItemType Directory -Path (Join-Path $feed 'feed-fixture'),$empty | Out-Null
            $filename='feed_fixture-1.0-cp313-cp313-win_amd64.whl'
            $wheel=Join-Path $feed $filename
            $zip=[IO.Compression.ZipFile]::Open($wheel,[IO.Compression.ZipArchiveMode]::Create)
            try {
                foreach ($item in @(
                    @{name='METADATA';text="Metadata-Version: 2.1`nName: feed-fixture`nVersion: 1.0`n"},
                    @{name='WHEEL';text="Wheel-Version: 1.0`nGenerator: fixture`nRoot-Is-Purelib: false`nTag: cp313-cp313-win_amd64`n"},
                    @{name='RECORD';text=''}
                )) {
                    $writer=[IO.StreamWriter]::new($zip.CreateEntry("feed_fixture-1.0.dist-info/$($item.name)").Open())
                    try { $writer.Write($item.text) } finally { $writer.Dispose() }
                }
            } finally { $zip.Dispose() }
            $entry=[pscustomobject]@{
                filename=$filename;source='pip';algorithm='SHA256';hash=(Get-FileHash $wheel).Hash.ToLowerInvariant()
            }
            "<a href='../$filename#sha256=$($entry.hash)'>$filename</a>" |
                Set-Content -LiteralPath (Join-Path $feed 'feed-fixture\index.html')
            $feedUri=([Uri]($feed+'\')).AbsoluteUri
            $emptyUri=([Uri]($empty+'\')).AbsoluteUri
            $config=Join-Path $Root 'pip-fixture.ini'
            "[global]`nindex-url = $feedUri`nextra-index-url =`nfind-links =`nno-index = false" |
                Set-Content -LiteralPath $config
            $env:PIP_CONFIG_FILE=$config
            $cache=Join-Path $Root 'pip-cache'
            $dest=Join-Path $Root 'pip-first'
            New-Item -ItemType Directory -Path $dest | Out-Null
            $first=Receive-ComparisonDependency $entry $dest $cache $Python
            if ($first.cache_status -cne 'miss' -or (Get-FileHash $first.path).Hash -ine $entry.hash) {
                throw 'Configured local pip feed did not produce the locked wheel.'
            }
            [ordered]@{test='pip-configured-local-index-and-pinned-wheel';passed=$true}

            "[global]`nindex-url = $emptyUri`nextra-index-url =`nfind-links =`nno-index = false" |
                Set-Content -LiteralPath $config
            $env:VIRTUAL_ENV=Join-Path $Root 'absent-virtual-environment'
            $dest=Join-Path $Root 'pip-hit'
            New-Item -ItemType Directory -Path $dest | Out-Null
            $hit=Receive-ComparisonDependency $entry $dest $cache ''
            if ($hit.cache_status -cne 'hit') { throw 'A cache hit unnecessarily required pip.' }
            'corrupt' | Set-Content -LiteralPath $hit.cache_path
            $dest=Join-Path $Root 'pip-corrupt'
            New-Item -ItemType Directory -Path $dest | Out-Null
            $rejected=$false
            try { $null=Receive-ComparisonDependency $entry $dest $cache '' } catch {
                if ($_.Exception.Message -notlike 'Cached dependency checksum mismatch:*') { throw }
                $rejected=$true
            }
            if (-not $rejected -or (Get-Content $hit.cache_path -Raw).Trim() -cne 'corrupt') {
                throw 'A corrupt wheel cache was accepted or overwritten.'
            }
            $env:VIRTUAL_ENV=$null
            [ordered]@{test='pip-cache-hit-without-pip-and-corruption-without-redownload';passed=$true}

            $dest=Join-Path $Root 'pip-unavailable'
            $failedCache=Join-Path $Root 'pip-unavailable-cache'
            New-Item -ItemType Directory -Path $dest | Out-Null
            $rejected=$false
            try { $null=Receive-ComparisonDependency $entry $dest $failedCache $Python } catch {
                if ($_.Exception.Message -notlike '*Configured pip download failed*No alternate source*') { throw }
                $rejected=$true
            }
            $logs=@(Get-ChildItem -LiteralPath $failedCache -Filter 'pip.log' -Recurse -File)
            if (-not $rejected -or $logs.Count -ne 1 -or
                (Get-Content $logs[0].FullName -Raw) -match 'https?://(?:pypi\.org|files\.pythonhosted\.org)') {
                throw 'An unavailable configured feed did not fail without a public fallback.'
            }
            [ordered]@{test='pip-configured-index-unavailable-no-public-fallback';passed=$true}

            $env:PIP_INDEX_URL=$feedUri
            $dest=Join-Path $Root 'pip-env-override'
            New-Item -ItemType Directory -Path $dest | Out-Null
            $null=Receive-ComparisonDependency $entry $dest (Join-Path $Root 'pip-env-cache') $Python
            [ordered]@{test='pip-environment-index-overrides-config-file';passed=$true}

            $bad=$entry.PSObject.Copy()
            $bad.hash='0'*64
            $dest=Join-Path $Root 'pip-hash-mismatch'
            $badCache=Join-Path $Root 'pip-hash-cache'
            New-Item -ItemType Directory -Path $dest | Out-Null
            $rejected=$false
            try { $null=Receive-ComparisonDependency $bad $dest $badCache $Python } catch {
                if ($_.Exception.Message -notlike '*Configured pip download failed*') { throw }
                $rejected=$true
            }
            if (-not $rejected -or (Test-Path (Join-Path $badCache "sha256\$($bad.hash)\$filename"))) {
                throw 'A wheel with the wrong pinned hash was published.'
            }
            [ordered]@{test='pip-hash-mismatch-never-publishes-cache-entry';passed=$true}

            $env:PIP_INDEX_URL=$null
            $env:PIP_CONFIG_FILE='nul'
            $default=@(& $Python -c "from pip._internal.commands import create_command; o, _ = create_command('download').parse_args([]); assert o.index_url == 'https://pypi.org/simple' and not o.extra_index_urls and not o.no_index; print('default-source-ok')")
            if ($LASTEXITCODE -ne 0 -or $default -cne 'default-source-ok') { throw 'Unconfigured pip did not retain its default source.' }
            [ordered]@{test='pip-unconfigured-default-selection-without-network';passed=$true}

            $venv=Join-Path $Root 'pip-virtual-env'
            & $Python -m venv --without-pip --system-site-packages $venv
            if ($LASTEXITCODE -ne 0) { throw 'Could not create the local pip virtual-environment fixture.' }
            "[global]`nindex-url = $feedUri`nextra-index-url =`nfind-links =`nno-index = false" |
                Set-Content -LiteralPath (Join-Path $venv 'pip.ini')
            $env:PIP_CONFIG_FILE=$null
            $env:VIRTUAL_ENV=$venv
            $dest=Join-Path $Root 'pip-venv-download'
            New-Item -ItemType Directory -Path $dest | Out-Null
            $null=Receive-ComparisonDependency $entry $dest (Join-Path $Root 'pip-venv-cache') $Python
            [ordered]@{test='pip-active-virtual-environment-site-configuration';passed=$true}
        } finally {
            foreach ($variable in Get-ChildItem Env: | Where-Object { $_.Name -like 'PIP_*' -or $_.Name -eq 'VIRTUAL_ENV' }) {
                [Environment]::SetEnvironmentVariable($variable.Name,$null,'Process')
            }
            foreach ($name in $saved.Keys) { [Environment]::SetEnvironmentVariable($name,$saved[$name],'Process') }
        }
    } $root $PipPython)
    $checks+=$pipChecks
}

Add-Type -TypeDefinition (Get-Content -LiteralPath (Join-Path $PSScriptRoot 'scripts\msbuild\BoundedProcess.cs') -Raw)
& (Get-Module ComparisonSupport) {
    param($Root)
    $script:gitSequence=0
    $logs=Join-Path $Root 'git-diagnostics'
    New-Item -ItemType Directory -Path $logs | Out-Null
    $rejected=$false
    try { $null=Invoke-ComparisonGit $Root $logs @('--invalid-comparison-fixture-option') } catch {
        if ($_.Exception.Message -notlike 'Git operation failed (exit *Log:*') { throw }
        $rejected=$true
    }
    $receipt=Get-Content -LiteralPath (Join-Path $logs 'git-001.log.json') -Raw | ConvertFrom-Json
    if (-not $rejected -or $receipt.ExitCode -eq 0 -or $receipt.TimedOut) {
        throw 'Git failure was not surfaced with a durable exit-code receipt.'
    }
} $root
$checks += [ordered]@{test='git-failure-visible-with-durable-process-receipt';passed=$true}

$launcherFixture=Join-Path $root 'isolated-launcher'
New-Item -ItemType Directory -Path $launcherFixture | Out-Null
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'Run-Comparison.ps1') -Destination $launcherFixture
@'
function Find-HandoffToolchain {
    Set-Content -LiteralPath (Join-Path $PSScriptRoot 'pid.txt') -Value $PID
    @{architecture='x64';process_architecture='x64'}
}
'@ | Set-Content -LiteralPath (Join-Path $launcherFixture 'HandoffSupport.psm1')
@'
function Read-ComparisonConfig($Path) {
    if ($Path -eq 'missing-fixture') { throw 'Intentional child configuration failure.' }
    @{cases=@(@{label='fixture-case'})}
}
function Resolve-ComparisonWorkParent { Join-Path $PSScriptRoot 'unused-work' }
'@ | Set-Content -LiteralPath (Join-Path $launcherFixture 'ComparisonSupport.psm1')
@'
function Assert-ComparisonSourceTree($SourceRoot,[switch]$SkipIntegrityChecks,[string]$ProfilePath) {
    Set-Content -LiteralPath (Join-Path $PSScriptRoot 'skip-integrity.txt') -Value ([bool]$SkipIntegrityChecks)
    Set-Content -LiteralPath (Join-Path $PSScriptRoot 'selected-profile.txt') -Value $ProfilePath
    @{comparison_file='comparison.json';smoke_cases=@(@{tests=@('Fixture.pass')})}
}
function Resolve-ComparisonSourceJson($Root,$RelativePath) { Join-Path $Root $RelativePath }
function Resolve-ComparisonCacheRoot { Join-Path $PSScriptRoot 'unused-cache' }
'@ | Set-Content -LiteralPath (Join-Path $launcherFixture 'BootstrapSupport.psm1')
$launcherTerminal=Join-Path $launcherFixture 'terminal.txt'
& (Join-Path $launcherFixture 'Run-Comparison.ps1') -Check 6> $launcherTerminal
$launcherLines=@(Get-Content -LiteralPath $launcherTerminal)
if (@($launcherLines -match '^Comparison started: ').Count -ne 1 -or
    @($launcherLines -match '^Comparison finished: ').Count -ne 1 -or
    $launcherLines[0] -notmatch '^Comparison started: \d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} [+-]\d{2}:\d{2}$' -or
    $launcherLines[-1] -notmatch '^Comparison finished: \d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} [+-]\d{2}:\d{2}$') {
    throw 'The launcher did not print exactly one timestamp pair across the fresh-process handoff.'
}
if ([int](Get-Content -LiteralPath (Join-Path $launcherFixture 'pid.txt')) -eq $PID) {
    throw 'The launcher reused the parent process containing a previously loaded runtime helper.'
}
if ((Get-Content -LiteralPath (Join-Path $launcherFixture 'skip-integrity.txt')).Trim() -cne 'True') {
    throw 'The default fast-mode switch was not forwarded through the fresh process.'
}
& (Join-Path $launcherFixture 'Run-Comparison.ps1') -Check -RepoIntegrityChecks:$true -ProfilePath '.\profile-ippe.json'
if ((Get-Content -LiteralPath (Join-Path $launcherFixture 'selected-profile.txt')).Trim() -cne '.\profile-ippe.json') {
    throw 'Profile selection was lost at the fresh-process boundary.'
}
if ((Get-Content -LiteralPath (Join-Path $launcherFixture 'skip-integrity.txt')).Trim() -cne 'False') {
    throw 'Explicit strict mode was lost at the fresh-process boundary.'
}
& (Join-Path $launcherFixture 'Run-Comparison.ps1') -Check -RepoIntegrityChecks:$false
if ((Get-Content -LiteralPath (Join-Path $launcherFixture 'skip-integrity.txt')).Trim() -cne 'True') {
    throw 'Explicit fast mode was lost at the fresh-process boundary.'
}
$rejected=$false
try { & (Join-Path $launcherFixture 'Run-Comparison.ps1') -Check -ConfigPath 'missing-fixture' 2>$null 6> $launcherTerminal } catch {
    if ($_.Exception.Message -notlike 'Comparison child process failed (exit *') { throw }
    $rejected=$true
}
if (-not $rejected) { throw 'A failed isolated launcher was reported as successful.' }
$launcherLines=@(Get-Content -LiteralPath $launcherTerminal)
if (@($launcherLines -match '^Comparison started: ').Count -ne 1 -or
    @($launcherLines -match '^Comparison finished: ').Count -ne 1 -or
    $launcherLines[-1] -notmatch '^Comparison finished: ') {
    throw 'The launcher lost or duplicated timestamps when its child failed.'
}
$checks += [ordered]@{test='loaded-helper-launcher-isolation-and-child-failure-propagation';passed=$true}

$freeze=Join-Path $PSScriptRoot 'scripts\msbuild\Invoke-CiPilot.ps1'
$protocolPath=Join-Path $root 'freeze\protocol.json'
$rejected=$false
try {
    & $freeze -Action Freeze -ProtocolPath $protocolPath -ConfigurationReceipt 'not-read.json' `
        -ReferenceHost 'not-read.json' -OutputRoot (Join-Path $root 'trials')
} catch {
    if ($_.Exception.Message -notlike 'Freeze requires *explicit tool-selection*') { throw }
    $rejected=$true
}
if (-not $rejected -or (Test-Path -LiteralPath $protocolPath)) { throw 'Freeze did not reject missing tools before writing state.' }
$pythonRoot=Join-Path $root 'fixture-python'
New-Item -ItemType Directory -Path (Join-Path $pythonRoot 'include') | Out-Null
$python=Join-Path $pythonRoot 'python.exe'
'fixture; never executed' | Set-Content -LiteralPath $python
'fixture' | Set-Content -LiteralPath (Join-Path $pythonRoot 'include\Python.h')
$configurationPath=Join-Path $root 'configuration.json'
Write-ComparisonJson @{
    status='configured_full_base_workload_pending_pilots';architecture='ARM64'
    workload_check=@{projects=@('opencv_test_core','opencv_test_calib3d','opencv_test_imgproc')}
    dependency_files=@(@{path=$python;sha256=(Get-FileHash $python).Hash})
} $configurationPath
$hostPath=Join-Path $root 'host.json'
Write-ComparisonJson @{} $hostPath
$toolsPath=Join-Path $root 'tools.json'
$executable=[Environment]::ProcessPath
Write-ComparisonJson @{
    architecture='ARM64';cmake=$executable;measurement_python=$python;preparer_python=$python
    bash=$executable;msbuild=$executable;compiler=$executable;linker=$executable
} $toolsPath
& $freeze -Action Freeze -ProtocolPath $protocolPath -ConfigurationReceipt $configurationPath `
    -ReferenceHost $hostPath -ToolsFile $toolsPath -OutputRoot (Join-Path $root 'trials')
$frozen=Get-Content -LiteralPath $protocolPath -Raw | ConvertFrom-Json
if ($frozen.cmake -cne $executable -or $frozen.measurement_python -cne $python -or
    @($frozen.frozen_files | Where-Object path -CEQ $toolsPath).Count -ne 1 -or
    $frozen.test_build_policy.msbuild_node_reuse -cne $false) {
    throw 'Freeze did not preserve the explicitly selected tools.'
}
$checks += [ordered]@{test='explicit-tools-required-and-frozen-without-execution';passed=$true}
$contract=Join-Path $root 'single-contract.json'
Write-ComparisonJson @{} $contract
$singleProtocol=Join-Path $root 'freeze\single.json'
$ippePath=Join-Path $PSScriptRoot 'profile-ippe.json'
$geometryConfiguration=Get-Content $configurationPath -Raw | ConvertFrom-Json
$geometryConfiguration.workload_check.projects=@('opencv_test_core','opencv_test_geometry','opencv_test_imgproc')
$geometryPath=Join-Path $root 'geometry-configuration.json'
Write-ComparisonJson $geometryConfiguration $geometryPath
& $freeze -Action Freeze -IndependentCase -BuildContract $contract -ProtocolPath $singleProtocol `
    -ConfigurationReceipt $geometryPath -ReferenceHost $hostPath -ToolsFile $toolsPath -ProfilePath $ippePath `
    -OutputRoot (Join-Path $root 'single-trial') -MinimumFreeMemoryGiB 16
$single=Get-Content $singleProtocol -Raw | ConvertFrom-Json
if (($single.order -join '|') -cne 'baseline' -or $single.order -isnot [array] -or
    $single.comparison_axis -cne 'independent_sources' -or $single.build_contract -cne $contract) {
    throw 'An independent case lost its single execution slot or captured contract.'
}
if ($single.minimum_free_memory_gib -ne 16 -or $frozen.minimum_free_memory_gib -ne 24) {
    throw 'Freeze did not preserve the requested or default free-memory gate.'
}
$checks += [ordered]@{test='single-case-protocol-with-captured-command';passed=$true}
$pose4=$frozen.smoke_cases | Where-Object binary -CEQ 'opencv_test_calib3d.exe'
$pose5=$single.smoke_cases | Where-Object binary -CEQ 'opencv_test_geometry.exe'
if ($pose4.tests -cnotcontains 'Calib3d_SolvePnP.generic' -or
    $pose4.tests -ccontains 'Calib3d_SolvePnP.accuracy_planar_tag' -or
    $pose5.tests -cnotcontains 'Calib3d_SolvePnP.accuracy_planar' -or
    $pose5.tests -cnotcontains 'Calib3d_SolvePnP.accuracy_planar_tag' -or
    @($single.frozen_files | Where-Object path -CEQ $ippePath).Count -ne 1) {
    throw 'Freeze lost the selected profile, IPPE tests or 4.x/5.x test binary mapping.'
}
$checks += [ordered]@{test='profile-driven-smoke-cases-and-compatible-project-selection';passed=$true}

$seedRoot=Join-Path $root 'minimal-seed'
New-Item -ItemType Directory -Path $seedRoot | Out-Null
'Inventory-only fixture; not a runnable OpenCV payload.' |
    Set-Content -LiteralPath (Join-Path $seedRoot 'fixture.txt')
$oldSeedProfile=$profile | ConvertTo-Json -Depth 10 | ConvertFrom-Json
$oldSeedProfile.PSObject.Properties.Remove('smoke_cases')
Write-ComparisonJson $oldSeedProfile (Join-Path $seedRoot 'profile.json')
Write-ComparisonJson @{
    schema_version=1;package_kind='local-functional-handoff';created_at=(Get-Date).ToString('o')
    files=@(Get-PackageInventory $seedRoot)
} (Join-Path $seedRoot 'package-manifest.json')
$assembled=Join-Path $root 'assembled'
& (Join-Path $PSScriptRoot 'New-ComparisonFolder.ps1') -SeedPackage $seedRoot `
    -Destination $assembled -ReceiptPath (Join-Path $root 'assembly.json')
$assembledProfile=Get-Content -LiteralPath (Join-Path $assembled 'payload\profile.json') -Raw | ConvertFrom-Json
if (($assembledProfile.smoke_cases | ConvertTo-Json -Depth 6) -cne ($profile.smoke_cases | ConvertTo-Json -Depth 6)) {
    throw 'Newly assembled legacy seed is missing the current profile tests.'
}
$runtime=Get-Content -LiteralPath (Join-Path $PSScriptRoot 'source-manifest.json') -Raw | ConvertFrom-Json
foreach ($file in $runtime.files) {
    if ((Get-FileHash -LiteralPath (Join-Path $assembled "payload\scripts\$($file.path)")).Hash -cne $file.sha256) {
        throw 'Seed assembly did not copy the complete local runtime closure.'
    }
}
$checks += [ordered]@{test='seed-assembly-uses-local-runtime-not-parent-checkout';passed=$true}
[ordered]@{checked_at=(Get-Date).ToString('o');status='passed';checks=$checks;actual_lab_accessed=$false;full_builds_executed=0} |
    ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $OutputPath -Encoding utf8
Write-Output 'Handoff identity, portable configuration, explicit-tool and local seed-assembly guards passed; no network or native build was used.'

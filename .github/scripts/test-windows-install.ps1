param(
    [Parameter(Mandatory)][ValidateSet('exe','msi')][string]$Format,
    [string]$Artifacts = 'downloads',
    [string]$AppName = 'QutzlSupport'
)
$ErrorActionPreference = 'Stop'
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_OS -ne 'Windows') {
    throw 'Run installer acceptance checks only on an ephemeral Windows Actions runner.'
}
if ($AppName -notmatch '^[A-Za-z0-9_][A-Za-z0-9_-]*$') { throw 'Invalid application identity.' }
$taskOutput = Join-Path $PWD 'installation-results'
New-Item -ItemType Directory -Path $taskOutput -Force | Out-Null
$taskInstaller = @(Get-ChildItem -LiteralPath $Artifacts -File | Where-Object Extension -eq ".$Format")
if ($taskInstaller.Count -ne 1) { throw "Expected one $Format installer." }
if ($Format -eq 'exe' -and $taskInstaller[0].VersionInfo.FileDescription -ne 'Qutzl Support') {
    throw 'The Windows executable must have the friendly Qutzl Support display name.'
}
& "$PSScriptRoot/verify-windows.ps1" -Directory $Artifacts
$taskInstallRoot = Join-Path $env:ProgramFiles $AppName
$taskInstalledExe = Join-Path $taskInstallRoot "$AppName.exe"
if (Test-Path -LiteralPath $taskInstallRoot) { throw 'Expected a fresh installation target.' }
$taskStateKey = if ($Format -eq 'msi') {
    "HKLM:\SOFTWARE\$AppName\InstallState\$AppName"
} else { "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\$AppName" }

function Invoke-TestInstaller([string]$Phase) {
    if ($Format -eq 'msi') {
        $taskLog = Join-Path $taskOutput "$Phase-msi.log"
        $taskOperation = switch ($Phase) { 'install' { '/i' }; 'repair' { '/fomus' }; 'uninstall' { '/x' } }
        $taskProcess = Start-Process -FilePath msiexec.exe -ArgumentList @(
            $taskOperation, ('"' + $taskInstaller[0].FullName + '"'), '/qn', '/norestart',
            'PRINTER=0', 'CREATESTARTMENUSHORTCUTS=1', 'CREATEDESKTOPSHORTCUTS=1',
            '/L*v', ('"' + $taskLog + '"')
        ) -WindowStyle Hidden -PassThru
    } else {
        $taskFile = if ($Phase -eq 'uninstall') { $taskInstalledExe } else { $taskInstaller[0].FullName }
        $taskArguments = if ($Phase -eq 'uninstall') { @('--uninstall') } else { @('--silent-install','printer=0') }
        $taskProcess = Start-Process -FilePath $taskFile -ArgumentList $taskArguments -WindowStyle Hidden -PassThru
    }
    if (!$taskProcess.WaitForExit(180000)) {
        & taskkill.exe /PID $taskProcess.Id /T /F | Out-Null
        throw "$Phase timed out."
    }
    $taskProcess.Refresh()
    if ($Format -eq 'msi' -and $taskProcess.ExitCode -notin @(0,3010)) {
        throw "$Phase failed with MSI exit code $($taskProcess.ExitCode)."
    }
}

function Read-ClientValue([string]$Switch) {
    # PowerShell may return early for GUI executables and close a pipeline
    # before Rust prints its CLI result. Own the pipes until the process exits.
    $taskInfo = [System.Diagnostics.ProcessStartInfo]::new()
    $taskInfo.FileName = $taskInstalledExe
    $taskInfo.Arguments = $Switch
    $taskInfo.UseShellExecute = $false
    $taskInfo.CreateNoWindow = $true
    $taskInfo.RedirectStandardOutput = $true
    $taskInfo.RedirectStandardError = $true
    $taskProbe = [System.Diagnostics.Process]::new()
    $taskProbe.StartInfo = $taskInfo
    try {
        if (!$taskProbe.Start()) { throw 'Could not start the installed CLI probe.' }
        $taskStdout = $taskProbe.StandardOutput.ReadToEndAsync()
        $taskStderr = $taskProbe.StandardError.ReadToEndAsync()
        if (!$taskProbe.WaitForExit(30000)) {
            $taskProbe.Kill($true)
            throw "Installed CLI probe timed out: $Switch"
        }
        $taskValue = $taskStdout.GetAwaiter().GetResult().Trim()
        $taskErrorText = $taskStderr.GetAwaiter().GetResult().Trim()
        if ($taskProbe.ExitCode -ne 0 -or !$taskValue) { throw "Installed CLI probe failed: $Switch ($taskErrorText)" }
        return $taskValue
    } finally { $taskProbe.Dispose() }
}

function Assert-Installed {
    $taskDeadline = [DateTime]::UtcNow.AddSeconds(90)
    $taskReady = $false
    do {
        $taskRegistration = Get-ItemProperty -LiteralPath $taskStateKey -ErrorAction SilentlyContinue
        $taskPendingService = Get-Service -Name $AppName -ErrorAction SilentlyContinue
        $taskServiceReady = $false
        if ($taskPendingService) {
            $taskServiceReady = $taskPendingService.Status -eq 'Running'
            $taskPendingService.Dispose()
        }
        if ((Test-Path -LiteralPath $taskInstalledExe) -and $taskRegistration.InstallLocation -and
            $taskRegistration.BuildDate -and $taskServiceReady) {
            $taskReady = $true
            break
        }
        Start-Sleep -Seconds 1
    } while ([DateTime]::UtcNow -lt $taskDeadline)
    if (!$taskReady) { throw 'Installer did not finish registration and service startup within 90 seconds.' }
    if ([IO.Path]::GetFullPath($taskRegistration.InstallLocation).TrimEnd('\') -ne $taskInstallRoot.TrimEnd('\')) {
        throw 'Installer registration points to a different application directory.'
    }
    $taskBuildDate = Read-ClientValue '--build-date'
    if ($taskBuildDate -notmatch '^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$' -or $taskRegistration.BuildDate -ne $taskBuildDate) {
        throw 'Installed build date disagrees with registration; this would show a false upgrade notice.'
    }
    $taskVersion = Read-ClientValue '--version'
    if ($taskVersion -notmatch '^\d+\.\d+\.\d+') { throw 'Installed executable did not report its version.' }
    & "$PSScriptRoot/verify-windows.ps1" -Directory $taskInstallRoot -AllowInstalledSystemBroker
    if ((Get-Item -LiteralPath $taskInstalledExe).VersionInfo.FileDescription -ne 'Qutzl Support') {
        throw 'The installed executable lost its friendly Windows display name.'
    }
    $taskService = Get-Service -Name $AppName -ErrorAction Stop
    try {
        $taskService.WaitForStatus([System.ServiceProcess.ServiceControllerStatus]::Running, [TimeSpan]::FromSeconds(30))
    } finally { $taskService.Dispose() }
    $taskLogo = Join-Path $taskInstallRoot 'data/flutter_assets/assets/logo.png'
    if ((Get-FileHash -LiteralPath $taskLogo).Hash -ne (Get-FileHash -LiteralPath (Join-Path $PSScriptRoot '../../branding/qutzl-support.png')).Hash) {
        throw 'The installed in-app logo does not match the blue Qutzl branding.'
    }
    if ($Format -eq 'exe') {
        if ((Get-Content -LiteralPath $taskForeignSentinel -Raw) -ne $taskForeignContents) { throw 'Unrelated RustDesk files were modified.' }
        if ((Get-ItemProperty -LiteralPath $taskForeignKey).InstallLocation -ne $taskForeignDirectory) {
            throw 'Unrelated RustDesk registration was modified.'
        }
    }
    return @{ version=$taskVersion; build_date=$taskBuildDate; service='Running'; signatures='Valid' }
}

if ($Format -eq 'exe') {
    # Reproduce an old upstream registration without installing/running upstream code.
    $taskForeignKey = 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\{54E86BC2-6C85-41F3-A9EB-1A94AC9B1F93}_is1'
    if (Test-Path -LiteralPath $taskForeignKey) { throw 'Foreign registry fixture already exists.' }
    $taskForeignDirectory = Join-Path $env:RUNNER_TEMP 'unrelated-rustdesk-install'
    New-Item -ItemType Directory -Path $taskForeignDirectory -Force | Out-Null
    $taskForeignSentinel = Join-Path $taskForeignDirectory 'RustDesk.exe'
    $taskForeignContents = 'Unrelated RustDesk installation must remain untouched.'
    [IO.File]::WriteAllText($taskForeignSentinel, $taskForeignContents)
    New-Item -Path $taskForeignKey -Force | Out-Null
    New-ItemProperty -LiteralPath $taskForeignKey -Name InstallLocation -Value $taskForeignDirectory -PropertyType String | Out-Null
    New-ItemProperty -LiteralPath $taskForeignKey -Name DisplayName -Value RustDesk -PropertyType String | Out-Null
}

Invoke-TestInstaller 'install'
$taskInitial = Assert-Installed
$taskSecondPhase = if ($Format -eq 'msi') { 'repair' } else { 'reinstall' }
if ($Format -eq 'msi') {
    $taskRepairTarget = Join-Path $taskInstallRoot 'data/flutter_assets/assets/logo.png'
    $taskExpectedLogoHash = (Get-FileHash -LiteralPath $taskRepairTarget).Hash
    Remove-Item -LiteralPath $taskRepairTarget
} else {
    $taskReinstallMarker = Join-Path $taskInstallRoot 'installer-acceptance-marker.txt'
    Set-Content -LiteralPath $taskReinstallMarker -Value 'Reinstallation should replace this directory.'
}
Invoke-TestInstaller $taskSecondPhase
if ($Format -eq 'exe') {
    # The portable launcher can exit before its install child starts replacing
    # the old directory; do not mistake the original installation for success.
    $taskDeadline = [DateTime]::UtcNow.AddSeconds(90)
    while ((Test-Path -LiteralPath $taskReinstallMarker) -and [DateTime]::UtcNow -lt $taskDeadline) { Start-Sleep -Seconds 1 }
}
$taskRepeated = Assert-Installed
if ($Format -eq 'exe' -and (Test-Path -LiteralPath $taskReinstallMarker)) { throw 'EXE reinstallation did not replace the installed directory.' }
if ($Format -eq 'msi' -and (Get-FileHash -LiteralPath $taskRepairTarget).Hash -ne $taskExpectedLogoHash) { throw 'MSI repair did not restore the missing logo.' }
Invoke-TestInstaller 'uninstall'
$taskDeadline = [DateTime]::UtcNow.AddSeconds(60)
while ((Test-Path -LiteralPath $taskInstalledExe) -and [DateTime]::UtcNow -lt $taskDeadline) { Start-Sleep -Seconds 1 }
if ((Test-Path -LiteralPath $taskInstalledExe) -or (Test-Path -LiteralPath $taskStateKey)) { throw 'Uninstall left the application or installation registration behind.' }
@{ format=$Format; identity=$AppName; installed=$taskInitial; repeated=$taskRepeated;
   lifecycle=@('install',$taskSecondPhase,'uninstall'); foreign_install_preserved=($Format -eq 'exe') } |
    ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $taskOutput "$Format.json") -Encoding utf8
Write-Host "$Format installation, $taskSecondPhase and removal passed for $AppName."

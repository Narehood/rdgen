param([Parameter(Mandatory)][string]$Directory, [switch]$AllowInstalledSystemBroker)
$ErrorActionPreference = 'Stop'
$taskRoot = (Resolve-Path -LiteralPath $Directory).ProviderPath
$taskSystemCopies = 0
$files = @(Get-ChildItem -LiteralPath $Directory -File -Recurse | Where-Object Extension -in '.exe','.dll','.msi')
if (!$files.Count) { throw 'No Windows binaries to verify.' }
foreach ($file in $files) {
    $signature = Get-AuthenticodeSignature -LiteralPath $file.FullName
    if ($signature.Status -ne 'Valid' -or !$signature.SignerCertificate) {
        throw "Missing valid signature: $($file.Name) ($($signature.Status))"
    }
    $publisher = $signature.SignerCertificate.GetNameInfo([Security.Cryptography.X509Certificates.X509NameType]::SimpleName, $false)
    if ($publisher -eq 'Qutzl LLC') {
        if (!$signature.TimeStamperCertificate) { throw "Missing signing timestamp: $($file.Name)" }
        continue
    }
    # EXE installation copies this OS component after release signing. Accept
    # only the exact trusted system binary, at its expected top-level path.
    if ($AllowInstalledSystemBroker -and $file.Name -eq 'RuntimeBroker_rustdesk.exe' -and $file.DirectoryName -eq $taskRoot) {
        $taskSystemBroker = Join-Path ([Environment]::GetFolderPath('System')) 'RuntimeBroker.exe'
        $taskSystemSignature = Get-AuthenticodeSignature -LiteralPath $taskSystemBroker
        if ($taskSystemSignature.Status -eq 'Valid' -and $publisher -eq 'Microsoft Windows' -and
            (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash -eq (Get-FileHash -LiteralPath $taskSystemBroker -Algorithm SHA256).Hash) {
            $taskSystemCopies++
            continue
        }
    }
    throw "Unexpected publisher or modified system component on $($file.Name): $publisher"
}
Write-Host "Verified $($files.Count - $taskSystemCopies) timestamped Qutzl LLC signatures."
if ($taskSystemCopies) { Write-Host "Verified $taskSystemCopies unchanged, trusted Windows system broker copy." }

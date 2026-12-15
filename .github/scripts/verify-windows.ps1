param([Parameter(Mandatory)][string]$Directory)
$ErrorActionPreference = 'Stop'
$files = @(Get-ChildItem -LiteralPath $Directory -File -Recurse | Where-Object Extension -in '.exe','.dll','.msi')
if (!$files.Count) { throw 'No Windows binaries to verify.' }
foreach ($file in $files) {
    $signature = Get-AuthenticodeSignature -LiteralPath $file.FullName
    if ($signature.Status -ne 'Valid' -or !$signature.SignerCertificate -or !$signature.TimeStamperCertificate) {
        throw "Missing valid timestamped signature: $($file.Name) ($($signature.Status))"
    }
    $publisher = $signature.SignerCertificate.GetNameInfo([Security.Cryptography.X509Certificates.X509NameType]::SimpleName, $false)
    if ($publisher -ne 'Qutzl LLC') { throw "Unexpected publisher on $($file.Name): $publisher" }
}
Write-Host "Verified $($files.Count) timestamped Qutzl LLC signatures."

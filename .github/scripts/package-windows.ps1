$ErrorActionPreference = 'Stop'
if ($env:appname -notmatch '^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$' -or $env:filename -notmatch '^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$') {
    throw 'Invalid build filename.'
}
Move-Item -LiteralPath './rustdesk/rustdesk.exe' -Destination "./rustdesk/$env:appname.exe"
python -m pip install -r ./libs/portable/requirements.txt
if ($LASTEXITCODE) { throw 'Could not install packer requirements.' }
Push-Location ./libs/portable
try {
    python ./generate.py -f ../../rustdesk/ -o . -e "../../rustdesk/$env:appname.exe"
    if ($LASTEXITCODE) { throw 'Portable packaging failed.' }
} finally { Pop-Location }
New-Item -ItemType Directory -Path SignOutput -Force | Out-Null
Copy-Item -LiteralPath './target/release/rustdesk-portable-packer.exe' -Destination "./SignOutput/$env:filename.exe"
$msiVersion = ''
if ($env:APP_VERSION -match '^(\d+)\.(\d+)\.(\d+)') {
    $msiVersion = "$($Matches[1]).$($Matches[2]).$($Matches[3])"
}
Push-Location ./res/msi
try {
    $parameters = @('preprocess.py', '--app-name', $env:appname, '--arp', '-d', '../../rustdesk')
    if ($msiVersion) { $parameters += @('--version', $msiVersion) }
    python @parameters
    if ($LASTEXITCODE) { throw 'MSI preprocessing failed.' }
    nuget restore msi.sln
    if ($LASTEXITCODE) { throw 'MSI restore failed.' }
    msbuild msi.sln -p:Configuration=Release -p:Platform=x64 /p:TargetVersion=Windows10
    if ($LASTEXITCODE) { throw 'MSI build failed.' }
    Copy-Item -LiteralPath './Package/bin/x64/Release/en-us/Package.msi' -Destination "../../SignOutput/$env:filename.msi"
} finally { Pop-Location }

<#
.SYNOPSIS
    Builds the installer package: dist\sap-rfc-mcp-installer-v<version>.zip
    Only whitelisted files are packaged (never .env files, passwords or logs).
#>
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$version = ([regex]::Match((Get-Content (Join-Path $root 'installer\install.ps1') -Raw), "\`$Version = '([^']+)'")).Groups[1].Value
if (-not $version) { throw 'Version not found in installer\install.ps1' }

$appFiles = 'server.py', 'nwrfc.py', 'test_connection.py', 'test_write.py', 'requirements.txt', '.env.example'
$installerFiles = 'install.cmd', 'install.ps1', 'uninstall.cmd', 'uninstall.ps1'

$dist = Join-Path $root 'dist'
$stage = Join-Path $dist 'sap-rfc-mcp-installer'
if (Test-Path $stage) { Remove-Item $stage -Recurse -Force }
New-Item -ItemType Directory -Force (Join-Path $stage 'app') | Out-Null

foreach ($f in $installerFiles) { Copy-Item (Join-Path $root "installer\$f") $stage }
Copy-Item (Join-Path $root 'docs\INSTALL.md') $stage
Copy-Item (Join-Path $root 'LICENSE') $stage
foreach ($f in $appFiles) { Copy-Item (Join-Path $root "src\$f") (Join-Path $stage 'app') }
Copy-Item (Join-Path $root 'README.md') (Join-Path $stage 'app')

# Safety net: never package secrets
$bad = Get-ChildItem $stage -Recurse -Force -File | Where-Object { $_.Name -eq '.env' -or $_.Extension -eq '.log' -or $_.Name -like '*.env' -and $_.Name -ne '.env.example' }
if ($bad) { throw "Forbidden files in package: $($bad.FullName -join ', ')" }

$zip = Join-Path $dist "sap-rfc-mcp-installer-v$version.zip"
if (Test-Path $zip) { Remove-Item $zip -Force }
Compress-Archive -Path $stage -DestinationPath $zip
Write-Host "Package built: $zip"
Get-ChildItem $stage -Recurse -File -Force | ForEach-Object { '  ' + $_.FullName.Substring($stage.Length + 1) }

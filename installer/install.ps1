<#
.SYNOPSIS
    Installer for sap-rfc-mcp - SAP ABAP (ADT) MCP server for Claude over RFC / SAProuter.

.DESCRIPTION
    1. Finds Python 3.10+ (64-bit)
    2. Copies the program, creates a virtualenv, pip installs dependencies
    3. Makes sure the SAP NW RFC SDK (sapnwrfc.dll) can be loaded
    4. Asks for the SAP connection data (password stored encrypted with DPAPI)
    5. Tests the connection (read only)
    6. Registers the server with Claude Code and/or Claude Desktop

    Run it again to add another SAP system or to update the program.
    No administrator rights needed.

.EXAMPLE
    .\install.cmd
.EXAMPLE
    .\install.cmd -SystemName DEV -AsHost 10.0.0.10 -SysNr 00 -SysId DEV -SapRouter "/H/saprouter.example.com/S/3299/H/" -Client 100 -User DEVUSER
#>
[CmdletBinding()]
param(
    [string]$InstallDir = (Join-Path $env:USERPROFILE 'sap-rfc-mcp'),
    [string]$SdkPath,
    [string]$SystemName,
    [string]$AsHost,
    [string]$SysNr,
    [string]$SysId,
    [string]$MsHost,
    [string]$Group,
    [string]$SapRouter,
    [string]$Client,
    [string]$User,
    [string]$Lang,
    [ValidateSet('', 'Y', 'N')][string]$ReadOnly = '',
    [ValidateSet('', 'Y', 'N')][string]$ClaudeCode = '',
    [ValidateSet('', 'Y', 'N')][string]$ClaudeDesktop = '',
    [switch]$NoPassword,
    [switch]$SkipTest,
    [switch]$Yes
)

$ErrorActionPreference = 'Stop'
$Version = '1.0.0'
$AppSrc = Join-Path $PSScriptRoot 'app'
$Utf8NoBom = New-Object System.Text.UTF8Encoding $false

# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------

function Write-Step([string]$N, [string]$Text) {
    Write-Host ''
    Write-Host "[$N] $Text" -ForegroundColor Cyan
}
function Write-Ok([string]$Text) { Write-Host "    OK  $Text" -ForegroundColor Green }
function Write-Note([string]$Text) { Write-Host "        $Text" -ForegroundColor Gray }
function Write-Problem([string]$Text) { Write-Host "    !!  $Text" -ForegroundColor Yellow }

function Stop-Install([string]$Text) {
    Write-Host ''
    Write-Host "FAILED: $Text" -ForegroundColor Red
    exit 1
}

function Get-Answer([string]$Prompt, [string]$Default = '', [string]$Value = '', [switch]$Required) {
    if ($Value) { return $Value.Trim() }
    while ($true) {
        $suffix = ''
        if ($Default) { $suffix = " [$Default]" }
        $a = Read-Host "    $Prompt$suffix"
        if (-not $a) { $a = $Default }
        if ($a -or -not $Required) { return "$a".Trim() }
        Write-Problem 'Required.'
    }
}

function Get-YesNo([string]$Prompt, [bool]$Default, [string]$Value = '') {
    if ($Value) { return ($Value -eq 'Y') }
    if ($Yes) { return $Default }
    $hint = 'y/N'
    if ($Default) { $hint = 'Y/n' }
    $a = Read-Host "    $Prompt ($hint)"
    if (-not $a) { return $Default }
    return ($a.Trim().ToUpper().StartsWith('Y'))
}

function Invoke-Native([string]$Exe, [string[]]$ArgList) {
    # Windows PowerShell 5.1 turns native stderr into errors when ErrorActionPreference=Stop. Avoid that.
    $old = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $out = & $Exe @ArgList 2>&1 | ForEach-Object { "$_" }
        return [pscustomobject]@{ Code = $LASTEXITCODE; Out = ($out -join "`n") }
    }
    finally { $ErrorActionPreference = $old }
}

function ConvertTo-PlainText([securestring]$Sec) {
    $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($Sec)
    try { return [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr) }
    finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr) }
}

function Find-Python {
    $cands = New-Object System.Collections.Generic.List[string]
    if (Get-Command py -ErrorAction SilentlyContinue) {
        $r = Invoke-Native 'py' @('-0p')
        foreach ($line in ($r.Out -split "`n")) {
            if ($line -match '([A-Za-z]:\\.*python\.exe)\s*$') { $cands.Add($Matches[1]) }
        }
    }
    foreach ($c in (Get-Command python, python3 -All -CommandType Application -ErrorAction SilentlyContinue)) {
        if ($c.Source -notlike '*\WindowsApps\*') { $cands.Add($c.Source) }
    }
    $best = $null
    foreach ($p in ($cands | Select-Object -Unique)) {
        if (-not (Test-Path $p)) { continue }
        $r = Invoke-Native $p @('-c', "import sys,struct;print(sys.version_info[0],sys.version_info[1],struct.calcsize('P')*8)")
        if ($r.Code -ne 0 -or -not $r.Out) { continue }
        $v = ($r.Out.Trim() -split '\s+')
        if ($v.Count -lt 3) { continue }
        $maj = [int]$v[0]; $min = [int]$v[1]; $bits = [int]$v[2]
        if ($maj -eq 3 -and $min -ge 10 -and $bits -eq 64) {
            if (-not $best -or $min -gt $best.Minor) {
                $best = [pscustomobject]@{ Path = $p; Minor = $min; Version = "$maj.$min" }
            }
        }
    }
    return $best
}

function Test-RfcSdk([string]$SdkHome) {
    if ($SdkHome) { $env:SAPNWRFC_HOME = $SdkHome } else { Remove-Item Env:SAPNWRFC_HOME -ErrorAction SilentlyContinue }
    $code = "import sys; sys.path.insert(0, r'$InstallDir'); import nwrfc; print(nwrfc.sdk_version())"
    return Invoke-Native $script:VenvPy @('-c', $code)
}

function Get-DesktopConfigFiles {
    $dirs = New-Object System.Collections.Generic.List[string]
    # Claude Desktop installed as MSIX keeps its config inside the package folder
    Get-ChildItem (Join-Path $env:LOCALAPPDATA 'Packages') -Directory -Filter 'Claude_*' -ErrorAction SilentlyContinue |
        ForEach-Object {
            $d = Join-Path $_.FullName 'LocalCache\Roaming\Claude'
            if (Test-Path $d) { $dirs.Add($d) }
        }
    $d = Join-Path $env:APPDATA 'Claude'
    if (Test-Path $d) { $dirs.Add($d) }
    return $dirs | ForEach-Object { Join-Path $_ 'claude_desktop_config.json' }
}

function Set-DesktopServer([string]$File, [string]$Name, [string]$Command, [string[]]$ArgList) {
    $cfg = New-Object psobject
    if (Test-Path $File) {
        Copy-Item $File "$File.bak" -Force
        $raw = [System.IO.File]::ReadAllText($File)
        if ($raw.Trim()) { $cfg = $raw | ConvertFrom-Json }
    }
    if (-not $cfg.PSObject.Properties['mcpServers']) {
        $cfg | Add-Member -NotePropertyName mcpServers -NotePropertyValue (New-Object psobject)
    }
    $entry = [pscustomobject]@{ command = $Command; args = [object[]]$ArgList }
    if ($cfg.mcpServers.PSObject.Properties[$Name]) {
        $cfg.mcpServers.$Name = $entry
    }
    else {
        $cfg.mcpServers | Add-Member -NotePropertyName $Name -NotePropertyValue $entry
    }
    [System.IO.File]::WriteAllText($File, ($cfg | ConvertTo-Json -Depth 32), $Utf8NoBom)
}

function Find-ClaudeCli {
    $c = Get-Command claude -ErrorAction SilentlyContinue
    if ($c) { return $c.Source }
    $p = Join-Path $env:USERPROFILE '.local\bin\claude.exe'
    if (Test-Path $p) { return $p }
    return $null
}

# --------------------------------------------------------------------------
Write-Host ''
Write-Host "=== sap-rfc-mcp installer  v$Version ===" -ForegroundColor White
Write-Host "Install folder: $InstallDir"

if (-not (Test-Path (Join-Path $AppSrc 'server.py'))) {
    Stop-Install "Folder 'app' not found next to install.ps1. Extract the whole ZIP first."
}

# 1. Python ------------------------------------------------------------------
Write-Step '1/6' 'Looking for Python 3.10+ (64-bit)'
$py = Find-Python
if (-not $py) {
    Write-Problem 'Python 3.10+ 64-bit not found.'
    Write-Note 'Install it from https://www.python.org/downloads/windows/ (Windows installer 64-bit),'
    Write-Note 'tick "Add python.exe to PATH", then run this installer again.'
    Stop-Install 'Python is not installed.'
}
Write-Ok "Python $($py.Version): $($py.Path)"

# 2. Program + virtualenv ----------------------------------------------------
Write-Step '2/6' 'Copying program files and installing libraries (virtualenv)'
New-Item -ItemType Directory -Force -Path $InstallDir, (Join-Path $InstallDir 'systems'), (Join-Path $InstallDir 'logs') | Out-Null
Get-ChildItem $AppSrc -File -Force | Copy-Item -Destination $InstallDir -Force
Write-Ok 'Program files copied'

$script:VenvPy = Join-Path $InstallDir '.venv\Scripts\python.exe'
if (-not (Test-Path $script:VenvPy)) {
    $r = Invoke-Native $py.Path @('-m', 'venv', (Join-Path $InstallDir '.venv'))
    if ($r.Code -ne 0) { Stop-Install "Could not create virtualenv:`n$($r.Out)" }
    Write-Ok 'Virtualenv created'
}
Write-Note 'pip install (needs internet, may take 1-2 minutes)...'
$r = Invoke-Native $script:VenvPy @('-m', 'pip', 'install', '--disable-pip-version-check', '-q', '--upgrade', '-r', (Join-Path $InstallDir 'requirements.txt'))
if ($r.Code -ne 0) {
    Write-Host $r.Out
    Stop-Install 'pip install failed. Check your internet connection / proxy (set HTTPS_PROXY if needed).'
}
Write-Ok 'MCP library installed'

# 3. SAP NW RFC SDK ------------------------------------------------------------
Write-Step '3/6' 'Checking the SAP NW RFC SDK (sapnwrfc.dll)'
$sdkHome = ''
$candidates = @()
if ($SdkPath) { $candidates += $SdkPath }
$candidates += ''                                    # PATH / System32
if ($env:SAPNWRFC_HOME) { $candidates += $env:SAPNWRFC_HOME }
$candidates += 'C:\nwrfcsdk'
$found = $false
foreach ($c in $candidates) {
    if ($c -and -not (Test-Path $c)) { continue }
    $r = Test-RfcSdk $c
    if ($r.Code -eq 0) { $sdkHome = $c; $found = $true; break }
}
while (-not $found) {
    Write-Problem 'sapnwrfc.dll cannot be loaded yet.'
    Write-Note 'Download "SAP NW RFC SDK 7.50" (Windows x64) from the SAP Software Center (S-user needed):'
    Write-Note '  https://me.sap.com/softwarecenter  -> search "SAP NW RFC SDK" (see SAP Note 2573790)'
    Write-Note 'Extract it, e.g. to C:\nwrfcsdk  (C:\nwrfcsdk\lib\sapnwrfc.dll must exist).'
    Write-Note 'It also needs the "Microsoft Visual C++ Redistributable x64" (2015-2022).'
    if ($r -and $r.Out) { Write-Note ("Detail: " + ($r.Out -split "`n" | Select-Object -Last 1)) }
    $p = Read-Host '    SDK folder path (empty = cancel)'
    if (-not $p) { Stop-Install 'SAP NW RFC SDK not available.' }
    $p = $p.Trim().Trim('"')
    if ((Split-Path $p -Leaf) -ieq 'lib' -and (Test-Path (Join-Path $p 'sapnwrfc.dll'))) { $p = Split-Path $p -Parent }
    if (-not (Test-Path (Join-Path $p 'lib\sapnwrfc.dll'))) { Write-Problem "No lib\sapnwrfc.dll in $p"; $r = $null; continue }
    $r = Test-RfcSdk $p
    if ($r.Code -eq 0) { $sdkHome = $p; $found = $true }
}
$where = 'system PATH'
if ($sdkHome) { $where = $sdkHome }
Write-Ok "RFC SDK $($r.Out.Trim()) ($where)"

# 4. Connection data ---------------------------------------------------------------
Write-Step '4/6' 'SAP connection data (same as your SAP Logon entry)'
do {
    $SystemName = Get-Answer 'System name (e.g. DEV, DEV100)' -Value $SystemName -Required
    $ok = $SystemName -match '^[A-Za-z0-9_-]{1,20}$'
    if (-not $ok) { Write-Problem 'Letters, digits, _ and - only, max 20 characters.'; $SystemName = '' }
} while (-not $ok)
$SystemName = $SystemName.ToUpper()
$envFile = Join-Path $InstallDir "systems\$SystemName.env"
if ((Test-Path $envFile) -and -not (Get-YesNo "Configuration $SystemName already exists. Overwrite?" $true)) {
    Stop-Install 'Cancelled by user.'
}

$useMs = [bool]$MsHost
if (-not $AsHost -and -not $MsHost) {
    $t = Get-Answer 'Connection type: 1 = Application Server (Custom Application Server), 2 = Message Server / Group' -Default '1'
    $useMs = ($t -eq '2')
}
if ($useMs) {
    $MsHost = Get-Answer 'Message Server (host/IP)' -Value $MsHost -Required
    $SysId = Get-Answer 'System ID (SID)' -Value $SysId -Required
    $Group = Get-Answer 'Group / Server' -Default 'PUBLIC' -Value $Group
}
else {
    $AsHost = Get-Answer 'Application Server (host/IP)' -Value $AsHost -Required
    $SysNr = Get-Answer 'Instance Number' -Default '00' -Value $SysNr
    $SysId = Get-Answer 'System ID (SID)' -Default $SystemName -Value $SysId
}
if ($PSBoundParameters.ContainsKey('SapRouter')) { $router = $SapRouter }
else { $router = Get-Answer 'SAProuter String (empty if not used)' }

Write-Host ''
Write-Note 'Client, User and Password = exactly what you type on the SAP GUI logon screen.'
Write-Note 'Client: 3 digits (e.g. 100). Not sure? Log on with SAP GUI -> System -> Status.'
do {
    $Client = Get-Answer 'Client (e.g. 100)' -Value $Client -Required
    $ok = $Client -match '^\d{3}$'
    if (-not $ok) { Write-Problem 'Client must be 3 digits, e.g. 100 or 010.'; $Client = '' }
} while (-not $ok)
$User = (Get-Answer 'SAP user' -Value $User -Required).ToUpper()
$Lang = (Get-Answer 'Logon language' -Default 'EN' -Value $Lang).ToUpper()

$pwBlob = ''
if (-not $NoPassword) {
    Write-Host ''
    Write-Note 'SAP password: case-sensitive. Nothing is shown while you type.'
    Write-Note 'Stored encrypted (Windows DPAPI) - only this Windows user can decrypt it.'
    Write-Note 'Initial/expired password? Log on and change it in SAP GUI first (RFC cannot change passwords).'
    while (-not $pwBlob) {
        $sec = Read-Host '    SAP password' -AsSecureString
        if ($sec.Length -eq 0) { Write-Problem 'Empty password.'; continue }
        $sec2 = Read-Host '    Repeat password' -AsSecureString
        if ((ConvertTo-PlainText $sec) -cne (ConvertTo-PlainText $sec2)) {
            Write-Problem 'Passwords do not match, try again.'
            continue
        }
        $pwBlob = ConvertFrom-SecureString $sec
    }
}
$ro = Get-YesNo 'Read-only mode (block create/change/activate)?' $false $ReadOnly

$lines = @(
    "# sap-rfc-mcp - system $SystemName (written by installer v$Version, $(Get-Date -Format 'yyyy-MM-dd HH:mm'))",
    "SAP_SYSTEM_NAME=$SystemName"
)
if ($useMs) { $lines += "SAP_MSHOST=$MsHost"; $lines += "SAP_GROUP=$Group" }
else { $lines += "SAP_ASHOST=$AsHost"; $lines += "SAP_SYSNR=$SysNr" }
$lines += "SAP_SYSID=$SysId"
if ($router) { $lines += "SAP_SAPROUTER=$router" }
$lines += "SAP_CLIENT=$Client"
$lines += "SAP_USER=$User"
$lines += "SAP_LANG=$Lang"
if ($pwBlob) { $lines += "SAP_PASSWD_DPAPI=$pwBlob" }
$lines += "SAP_READ_ONLY=$($ro.ToString().ToLower())"
if ($sdkHome) { $lines += "SAPNWRFC_HOME=$sdkHome" }
[System.IO.File]::WriteAllLines($envFile, [string[]]$lines, $Utf8NoBom)
Write-Ok "Configuration saved: $envFile"

# 5. Connection test ----------------------------------------------------------------
Write-Step '5/6' 'Connection test (read only)'
$testOk = $true
if ($SkipTest) {
    Write-Note 'Skipped (-SkipTest).'
}
else {
    Remove-Item Env:SAPNWRFC_HOME -ErrorAction SilentlyContinue
    $r = Invoke-Native $script:VenvPy @((Join-Path $InstallDir 'test_connection.py'), '--env', $envFile)
    $r.Out -split "`n" | ForEach-Object { Write-Host "        $_" }
    $testOk = ($r.Code -eq 0)
    if ($testOk) { Write-Ok 'Connection works' }
    else {
        Write-Problem 'Connection test failed. See Troubleshooting in docs/INSTALL.md.'
        if (-not (Get-YesNo 'Register with Claude anyway?' $false)) {
            Write-Note "Fix the problem and run install.cmd again (configuration kept in $envFile)."
            exit 2
        }
    }
}

# 6. Register with Claude -----------------------------------------------------------
Write-Step '6/6' 'Registering with Claude'
$serverName = "sap-$($SystemName.ToLower())-rfc"
$serverPy = Join-Path $InstallDir 'server.py'
$argList = @($serverPy, '--env', $envFile)
$registered = @()

$cli = Find-ClaudeCli
if ($cli) {
    if (Get-YesNo "Register with Claude Code as '$serverName'?" $true $ClaudeCode) {
        Invoke-Native $cli @('mcp', 'remove', $serverName, '-s', 'user') | Out-Null
        $r = Invoke-Native $cli (@('mcp', 'add', $serverName, '--scope', 'user', '--', $script:VenvPy) + $argList)
        if ($r.Code -eq 0) { Write-Ok "Claude Code: $serverName"; $registered += 'Claude Code' }
        else { Write-Problem "claude mcp add failed: $($r.Out)" }
    }
}
else {
    Write-Note 'Claude Code CLI (claude) not found - skipped.'
}

$desktopFiles = @(Get-DesktopConfigFiles)
if ($desktopFiles.Count -gt 0) {
    if (Get-YesNo "Register with Claude Desktop as '$serverName'?" $true $ClaudeDesktop) {
        foreach ($f in $desktopFiles) {
            try { Set-DesktopServer $f $serverName $script:VenvPy $argList; Write-Ok "Claude Desktop: $f" }
            catch { Write-Problem "Could not write $f : $_" }
        }
        $registered += 'Claude Desktop'
    }
}
else {
    Write-Note 'Claude Desktop not found - skipped.'
}

if ($registered.Count -eq 0) {
    Write-Note 'Not registered anywhere. Register manually with:'
    Write-Note "  claude mcp add $serverName --scope user -- `"$($script:VenvPy)`" `"$serverPy`" --env `"$envFile`""
}

# Summary --------------------------------------------------------------------------
Write-Host ''
Write-Host '=== Done ===' -ForegroundColor Green
Write-Host "  MCP server   : $serverName"
Write-Host "  Program      : $InstallDir"
Write-Host "  Configuration: $envFile"
if ($registered.Count -gt 0) { Write-Host "  Registered in: $($registered -join ', ')" }
Write-Host ''
Write-Host '  Next steps:'
Write-Host '   - Claude Code   : start a NEW session, check with  claude mcp list'
Write-Host '   - Claude Desktop: quit completely (tray icon -> Quit) and start it again'
Write-Host "   - Try: `"Read the source of program RSPARAM in $SystemName`""
Write-Host '   - Add another system: run install.cmd again'
Write-Host ''
if (-not $testOk) { exit 2 }

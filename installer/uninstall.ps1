<#
.SYNOPSIS
    Uninstaller for sap-rfc-mcp.

.EXAMPLE
    .\uninstall.cmd                    # remove all systems + the program folder
.EXAMPLE
    .\uninstall.cmd -SystemName DEV    # remove one system only
#>
[CmdletBinding()]
param(
    [string]$InstallDir = (Join-Path $env:USERPROFILE 'sap-rfc-mcp'),
    [string]$SystemName,
    [switch]$Yes
)

$ErrorActionPreference = 'Stop'
$Utf8NoBom = New-Object System.Text.UTF8Encoding $false

function Invoke-Native([string]$Exe, [string[]]$ArgList) {
    $old = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $out = & $Exe @ArgList 2>&1 | ForEach-Object { "$_" }
        return [pscustomobject]@{ Code = $LASTEXITCODE; Out = ($out -join "`n") }
    }
    finally { $ErrorActionPreference = $old }
}

function Get-DesktopConfigFiles {
    $dirs = New-Object System.Collections.Generic.List[string]
    Get-ChildItem (Join-Path $env:LOCALAPPDATA 'Packages') -Directory -Filter 'Claude_*' -ErrorAction SilentlyContinue |
        ForEach-Object {
            $d = Join-Path $_.FullName 'LocalCache\Roaming\Claude'
            if (Test-Path $d) { $dirs.Add($d) }
        }
    $d = Join-Path $env:APPDATA 'Claude'
    if (Test-Path $d) { $dirs.Add($d) }
    return $dirs | ForEach-Object { Join-Path $_ 'claude_desktop_config.json' } | Where-Object { Test-Path $_ }
}

$cli = (Get-Command claude -ErrorAction SilentlyContinue).Source
if (-not $cli) {
    $p = Join-Path $env:USERPROFILE '.local\bin\claude.exe'
    if (Test-Path $p) { $cli = $p }
}

$systemsDir = Join-Path $InstallDir 'systems'
if ($SystemName) { $names = @($SystemName.ToUpper()) }
else { $names = @(Get-ChildItem $systemsDir -Filter '*.env' -ErrorAction SilentlyContinue | ForEach-Object { $_.BaseName }) }

Write-Host ''
Write-Host '=== Uninstall sap-rfc-mcp ===' -ForegroundColor White
Write-Host "Folder : $InstallDir"
Write-Host "Systems: $(if ($names.Count) { $names -join ', ' } else { '(none)' })"
if (-not $SystemName) { Write-Host 'The program folder will be deleted too.' }
if (-not $Yes) {
    $a = Read-Host 'Continue? (y/N)'
    if (-not "$a".Trim().ToUpper().StartsWith('Y')) { Write-Host 'Cancelled.'; exit 0 }
}

foreach ($n in $names) {
    $server = "sap-$($n.ToLower())-rfc"
    if ($cli) {
        $r = Invoke-Native $cli @('mcp', 'remove', $server, '-s', 'user')
        if ($r.Code -eq 0) { Write-Host "  OK  Claude Code: $server removed" -ForegroundColor Green }
    }
    foreach ($f in (Get-DesktopConfigFiles)) {
        $cfg = [System.IO.File]::ReadAllText($f) | ConvertFrom-Json
        if ($cfg.mcpServers -and $cfg.mcpServers.PSObject.Properties[$server]) {
            Copy-Item $f "$f.bak" -Force
            $cfg.mcpServers.PSObject.Properties.Remove($server)
            [System.IO.File]::WriteAllText($f, ($cfg | ConvertTo-Json -Depth 32), $Utf8NoBom)
            Write-Host "  OK  Claude Desktop: $server removed ($f)" -ForegroundColor Green
        }
    }
    Remove-Item (Join-Path $systemsDir "$n.env") -Force -ErrorAction SilentlyContinue
    Write-Host "  OK  Configuration $n removed" -ForegroundColor Green
}

if (-not $SystemName -and (Test-Path $InstallDir)) {
    Remove-Item $InstallDir -Recurse -Force
    Write-Host "  OK  Folder $InstallDir deleted" -ForegroundColor Green
}
Write-Host ''
Write-Host 'Done. Restart Claude Desktop / start a new Claude Code session.' -ForegroundColor Green

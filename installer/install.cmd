@echo off
rem sap-rfc-mcp installer - double-click this file.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" %*
echo.
pause

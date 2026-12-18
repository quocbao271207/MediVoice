@echo off
setlocal
cd /d "%~dp0"
echo MediVoice 2.1.3 - Windows 10/11 x64
echo Internet is required on first setup. Read THIRD_PARTY_NOTICES.md before use.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" %*
set "rc=%ERRORLEVEL%"
if not defined MEDIVOICE_NO_PAUSE pause
exit /b %rc%

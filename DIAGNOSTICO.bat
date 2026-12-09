@echo off
setlocal
powershell.exe -NoLogo -NoProfile -ExecutionPolicy RemoteSigned -File "%~dp0scripts\diagnostic.ps1" %*
exit /b %ERRORLEVEL%

@echo off
setlocal
powershell.exe -NoLogo -NoProfile -ExecutionPolicy RemoteSigned -File "%~dp0scripts\install.ps1" -Repair %*
set "MANGA_EXIT=%ERRORLEVEL%"
if not "%MANGA_EXIT%"=="0" echo La reparacion termino con un error. Revisa el mensaje anterior.
exit /b %MANGA_EXIT%

@echo off
setlocal
powershell.exe -NoLogo -NoProfile -ExecutionPolicy RemoteSigned -File "%~dp0scripts\install.ps1" %*
set "MANGA_EXIT=%ERRORLEVEL%"
if not "%MANGA_EXIT%"=="0" echo La instalacion termino con un error. Revisa el mensaje anterior.
exit /b %MANGA_EXIT%

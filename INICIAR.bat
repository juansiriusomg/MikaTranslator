@echo off
setlocal
set "PYTHONNOUSERSITE=1"
set "PYTHONUTF8=1"
pushd "%~dp0" || exit /b 1
if not exist ".venv\Scripts\pythonw.exe" (
    echo Ejecuta INSTALAR.bat para preparar Manga Translation Studio.
    popd
    exit /b 1
)
if not exist "app\ui.py" (
    echo No se encontro el modulo de la aplicacion. Revisa que la carpeta del proyecto este completa.
    popd
    exit /b 1
)
start "Manga Translation Studio" ".venv\Scripts\pythonw.exe" -m app.ui
set "MANGA_EXIT=%ERRORLEVEL%"
popd
exit /b %MANGA_EXIT%

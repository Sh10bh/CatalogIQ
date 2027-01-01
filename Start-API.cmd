@echo off
setlocal
pushd "%~dp0" || exit /b 1
if not exist ".venv\Scripts\python.exe" goto setup
".venv\Scripts\python.exe" -c "import catalogiq.api, uvicorn" >nul 2>&1
if errorlevel 1 goto setup
".venv\Scripts\python.exe" scripts\local_api.py
if errorlevel 1 goto failure
popd
exit /b 0

:setup
echo Run Start-CatalogIQ.cmd in this extracted folder first.
:failure
popd
pause
exit /b 1

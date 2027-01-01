@echo off
setlocal
pushd "%~dp0" || exit /b 1
if exist ".venv\Scripts\python.exe" goto existing
py -3.12 --version >nul 2>&1
if not errorlevel 1 goto launcher
python -c "import sys; sys.exit(sys.version_info < (3, 12))" >nul 2>&1
if not errorlevel 1 goto direct
echo Install Python 3.12 for Windows, then open this file again.
goto failure

:existing
".venv\Scripts\python.exe" bootstrap.py
goto check

:launcher
py -3.12 bootstrap.py
goto check

:direct
python bootstrap.py

:check
if errorlevel 1 goto failure
where code >nul 2>&1
if not errorlevel 1 call code .
popd
pause
exit /b 0

:failure
echo Setup incomplete. See the message above.
popd
pause
exit /b 1

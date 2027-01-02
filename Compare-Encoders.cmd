@echo off
setlocal
pushd "%~dp0"
set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" (
    echo Run Start-CatalogIQ.cmd first, then run this comparison again.
    goto fail
)
echo Preparing optional CPU encoders for the synthetic stationery demo.
echo The first run downloads about 151 MB of model files plus Python dependencies.
"%PY%" -m pip install --disable-pip-version-check -e ".[semantic]"
if errorlevel 1 goto fail
"%PY%" -m catalogiq.compare_encoders --demo --download --out "data\demo-encoders-%RANDOM%-%RANDOM%.json"
if errorlevel 1 goto fail
popd
pause
exit /b 0
:fail
echo Comparison stopped. Check the message above.
popd
pause
exit /b 1

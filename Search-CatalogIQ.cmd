@echo off
setlocal
pushd "%~dp0" || exit /b 1
if not exist ".venv\Scripts\python.exe" goto setup
echo CatalogIQ - choose a local catalogue
echo 1  Electronics demo - try: products under 500 rupees
echo 2  Stationery demo - try: notebooks between 100 and 300
if exist "data\search-v1\manifest.json" goto private_option
choice /C 12 /N /M "Press 1 or 2: "
if errorlevel 2 goto stationery
goto electronics
:private_option
echo 3  Private offline catalogue - no verified prices or stock
choice /C 123 /N /M "Press 1, 2 or 3: "
if errorlevel 3 goto private
if errorlevel 2 goto stationery
:electronics
".venv\Scripts\python.exe" -m catalogiq.search --demo
goto done
:stationery
".venv\Scripts\python.exe" -m catalogiq.search --stationery
goto done
:private
".venv\Scripts\python.exe" -m catalogiq.search --index "data\search-v1" --snapshot "data\store-v1"
goto done
:setup
echo Run Start-CatalogIQ.cmd first to install this version.
:done
popd
pause

@echo off
setlocal
set "RANKING=--faiss"
if /I "%~1"=="hybrid" set "RANKING=--hybrid"
pushd "%~dp0"
set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" (
    echo Run Start-CatalogIQ.cmd first, then open this launcher again.
    goto fail
)
"%PY%" -c "import faiss, onnxruntime, tokenizers" >nul 2>&1
if not errorlevel 1 goto ready
echo Installing the optional local search packages.
"%PY%" -m pip install --disable-pip-version-check -e ".[semantic]"
if errorlevel 1 goto fail
:ready
echo CatalogIQ - Offline search %RANKING%
echo The first use downloads English MiniLM if it is missing, about 24 MB.
echo 1  Stationery demo - try: pencils for sketching under 500
echo 2  Electronics demo - try: reading light
set "PRIVATE=data\day9"
if exist "data\day10\faiss\manifest.json" set "PRIVATE=data\day10"
if exist "data\day11\faiss\manifest.json" set "PRIVATE=data\day11"
if exist "data\day12\faiss\manifest.json" set "PRIVATE=data\day12"
if exist "%PRIVATE%\faiss\manifest.json" goto choice_private
choice /C 12 /N /M "Press 1 or 2: "
if errorlevel 2 goto electronics
goto stationery
:choice_private
echo 3  Private offline catalogue - text search only
choice /C 123 /N /M "Press 1, 2 or 3: "
if errorlevel 3 goto private
if errorlevel 2 goto electronics
:stationery
set "SOURCE=--stationery"
set "SAVED=data\demo-faiss\stationery"
goto build
:electronics
set "SOURCE=--demo"
set "SAVED=data\demo-faiss\electronics"
:build
if exist "%SAVED%\manifest.json" goto search
"%PY%" -m catalogiq.build_vectors %SOURCE% --out "%SAVED%" --download
if errorlevel 1 goto fail
goto search
:private
set "SOURCE=--index %PRIVATE%\index"
set "SAVED=%PRIVATE%\faiss"
:search
"%PY%" -m catalogiq.search %SOURCE% %RANKING% "%SAVED%" --download
if errorlevel 1 goto fail
popd
pause
exit /b 0
:fail
echo Search stopped. Check the message above.
popd
pause
exit /b 1

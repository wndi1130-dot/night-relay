@echo off
setlocal
cd /d "%~dp0"
set "PYTHONPATH="
set "PYTHONHOME="
set "PYTHONNOUSERSITE=1"
set "PYTHONUTF8=1"
set "PYTHONDONTWRITEBYTECODE=1"
set "OPENBLAS_NUM_THREADS=1"
set "NRPY=%~dp0runtime\python.exe"
if not exist "%NRPY%" set "NRPY=%~dp0app\.venv\Scripts\python.exe"
if not exist "%NRPY%" (
 echo The local Python runtime was not found. Extract the full offline package.
 pause
 exit /b 1
)
set "PYTEST_DISABLE_PLUGIN_AUTOLOAD=1"
set "PYTEST_ADDOPTS="
set "NIGHT_RELAY_DB="
set "DEFAULT_HOLD_TTL_SEC="
set "PUBLIC_BASE_URL="
echo NIGHT RELAY    /    Offline checks with temporary test data
"%NRPY%" -B -X utf8 -m pytest app/tests -q -p no:cacheprovider --tb=short
set "NRRESULT=%ERRORLEVEL%"
if "%NRRESULT%"=="0" (
 echo Checks passed. Open 01 or 02 to start the demo.
) else (
 echo A check failed. Save this output and use the backup video if needed.
)
if /i not "%~1"=="--no-pause" pause
exit /b %NRRESULT%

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
"%NRPY%" -B -X utf8 -m app.launch --phone --internet
if errorlevel 1 (
 echo If the server is unavailable, open the backup demo video.
 pause
 exit /b 1
)

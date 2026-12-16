@echo off
setlocal
cd /d "%~dp0"
set "PYTHON=%LocalAppData%\Programs\Python\Python312\python.exe"
if exist ".venv\Scripts\python.exe" set "PYTHON=%CD%\.venv\Scripts\python.exe"
if exist "%PYTHON%" (
  "%PYTHON%" pilot.py --open %*
) else (
  py -3.12 pilot.py --open %*
)
if errorlevel 1 pause

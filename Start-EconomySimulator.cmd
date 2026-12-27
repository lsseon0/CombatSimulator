@echo off
rem EconomySimulator - one-click start for Windows.
rem Double-click: starts "python -m growthsim serve" on 127.0.0.1 and opens the default browser when ready.
rem If this folder's simulator is already running, only the browser is opened again.
rem Without an argument: port 8765, or the next free port if another program uses 8765.
rem Optional: Start-EconomySimulator.cmd 8766   (use exactly this port)
setlocal EnableExtensions
title EconomySimulator
cd /d "%~dp0"
if errorlevel 1 (
  echo [ERROR] Cannot open the folder of this file: "%~dp0"
  goto :fail
)

set "PORT=8765"
set "AUTO= --auto-port"
if not "%~1"=="" set "PORT=%~1"
if not "%~1"=="" set "AUTO="
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "PYTHONDONTWRITEBYTECODE=1"

rem --- find Python 3.10 or newer: "py -3" first, then "python" ---
set "PY="
py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
if not errorlevel 1 set "PY=py -3"
if not defined PY (
  python -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
  if not errorlevel 1 set "PY=python"
)
if not defined PY goto :nopython

echo EconomySimulator folder: "%CD%"
echo Python: %PY%
echo Starting web server on http://127.0.0.1:%PORT%/ ...
echo.
%PY% -m growthsim serve --host 127.0.0.1 --port %PORT% --open%AUTO%
set "RC=%ERRORLEVEL%"
if "%RC%"=="0" goto :eof
echo.
if "%RC%"=="2" echo [ERROR] Port %PORT% is used by another program. Close it or run: Start-EconomySimulator.cmd 8766
if "%RC%"=="3" echo [ERROR] Port %PORT% is used by a EconomySimulator copy in another folder.
if "%RC%"=="4" echo [ERROR] The server failed to start. See the error message above.
if "%RC%"=="5" echo [ERROR] An older server of this folder is still running. Close its window, then run this file again.
echo [ERROR] EconomySimulator stopped with exit code %RC%. See the message above.
goto :fail

:nopython
echo [ERROR] Python 3.10 or newer was not found ("py -3" and "python" were tried).
echo         Install Python from https://www.python.org/downloads/windows/
echo         and check "Add python.exe to PATH" during setup. Then double-click this file again.
echo.
echo Python found on this PC (if any):
py -3 --version 2>nul
python --version 2>nul

:fail
echo.
pause
exit /b 1

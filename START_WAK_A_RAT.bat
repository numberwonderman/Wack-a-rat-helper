@echo off
title Wak-A-Rat Helper
cd /d "%~dp0"
set PY=py
where py >nul 2>nul || set PY=python
%PY% --version >nul 2>nul
if errorlevel 1 (
  echo.
  echo   PYTHON IS NOT INSTALLED YET.
  echo   Get it from python.org, then open this file again.
  echo.
  pause
  exit /b
)
%PY% -c "import mss, pynput, numpy" >nul 2>nul
if errorlevel 1 (
  echo   First time only: installing. Please wait...
  %PY% -m pip install mss pynput numpy
)
%PY% wak_a_rat.py %*
echo.
pause

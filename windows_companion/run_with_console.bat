@echo off
setlocal
cd /d "%~dp0"
title PC Controller - Live Console

set "PY="
if exist "D:\Python311\python.exe" set "PY=D:\Python311\python.exe"
if not defined PY for /f "delims=" %%i in ('where python 2^>nul') do if not defined PY if exist "%%i" set "PY=%%i"
if not defined PY set "PY=python.exe"

echo Starting PC Controller with live console output...
echo Web Dashboard: http://127.0.0.1:8750
echo Scanning for ESP32 Controller...
echo.

"%PY%" "%~dp0controller.py" --open
pause

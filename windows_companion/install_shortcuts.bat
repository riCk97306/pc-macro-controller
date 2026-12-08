@echo off
setlocal
cd /d "%~dp0"

echo ======================================================
echo   PC Controller - Desktop ^& Startup Shortcuts Setup
echo ======================================================
echo.

set "PYW="
if exist "D:\Python311\pythonw.exe" set "PYW=D:\Python311\pythonw.exe"
if not defined PYW for /f "delims=" %%i in ('where pythonw 2^>nul') do if not defined PYW if exist "%%i" set "PYW=%%i"
if not defined PYW for /f "delims=" %%i in ('where python 2^>nul') do if not defined PYW if exist "%%~dpipythonw.exe" set "PYW=%%~dpipythonw.exe"

if not defined PYW (
    echo Pythonw not found in standard paths. Falling back to default pythonw...
    set "PYW=pythonw.exe"
)

echo Using Pythonw: %PYW%
echo.

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0make_shortcuts.ps1" -Pyw "%PYW%" -Startup "Y"

echo.
echo ======================================================
echo  Setup Completed Successfully!
echo  * Desktop Shortcut: "PC Controller.lnk"
echo  * Windows Startup:  "PC Controller.lnk" (Auto-connects on boot)
echo ======================================================
echo.
pause

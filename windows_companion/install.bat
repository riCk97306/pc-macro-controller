@echo off
setlocal
cd /d "%~dp0"
net session >nul 2>&1 || (echo Right-click install.bat and choose "Run as administrator". & pause & exit /b 1)

set "PYW="
for /f "delims=" %%i in ('where pythonw 2^>nul') do if not defined PYW if exist "%%i" set "PYW=%%i"
if not defined PYW for /f "delims=" %%i in ('py -3 -c "import sys,os;print(os.path.join(os.path.dirname(sys.executable),'pythonw.exe'))" 2^>nul') do if exist "%%i" set "PYW=%%i"
if not defined PYW for /f "delims=" %%i in ('where python 2^>nul') do if not defined PYW if exist "%%~dpipythonw.exe" set "PYW=%%~dpipythonw.exe"

:ask
if not defined PYW (
  echo Could not find Python automatically.
  set /p PYW=Paste the full path to pythonw.exe: 
)
set "PYW=%PYW:"=%"
if not exist "%PYW%" (echo "%PYW%" does not exist. & set "PYW=" & goto ask)

echo Using %PYW%
netsh advfirewall firewall delete rule name="PCController TCP" >nul 2>&1
netsh advfirewall firewall delete rule name="PCController UDP" >nul 2>&1
netsh advfirewall firewall add rule name="PCController TCP" dir=in action=allow protocol=TCP localport=8765 profile=private >nul
netsh advfirewall firewall add rule name="PCController UDP" dir=in action=allow protocol=UDP localport=8767 profile=private >nul
set /p STARTUP=Start automatically with Windows? (Y/N): 
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0make_shortcuts.ps1" -Pyw "%PYW%" -Startup "%STARTUP%"
echo.
echo Done. Use the "PC Controller" shortcut on your desktop.
start "" "%PYW%" "%~dp0controller.py" --open
pause
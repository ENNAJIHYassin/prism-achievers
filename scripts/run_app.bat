@echo off
rem SPDX-License-Identifier: GPL-3.0-or-later
rem Starts the Prism Achievers app in the system tray, from source (packaging\build_app.bat makes the .exe).
cd /d "%~dp0.."
call scripts\find_python.bat || exit /b 1
"%PYEXE%" -c "import PIL, pystray, websocket" >nul 2>nul
if errorlevel 1 (
  echo Installing what the app needs ^(one time^)...
  "%PYEXE%" -m pip install --user -r requirements.txt
)
rem pythonw runs it without a console window; it lives in the tray (look near the clock).
for %%i in ("%PYEXE%") do set "PYW=%%~dpipythonw.exe"
if exist "%PYW%" (
  start "" "%PYW%" -m prism
) else (
  start "" "%PYEXE%" -m prism
)
echo Prism Achievers is starting in the system tray (near the clock; it may be under the ^^ arrow).
timeout /t 5 >nul

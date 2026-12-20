@echo off
rem SPDX-License-Identifier: GPL-3.0-or-later
rem Shows your achievements inside Steam, on the game's library page. The first time, restart Steam when asked.
cd /d "%~dp0.."
call scripts\find_python.bat || exit /b 1
"%PYEXE%" -c "import PIL, websocket" >nul 2>nul
if errorlevel 1 (
  echo Installing Pillow and websocket-client ^(one time^)...
  "%PYEXE%" -m pip install --user pillow websocket-client
)
"%PYEXE%" -m prism steam-panel run
echo.
pause

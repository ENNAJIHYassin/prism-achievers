@echo off
rem SPDX-License-Identifier: GPL-3.0-or-later
rem Turns the Steam panel off: removes Steam's debugging flag. Restart Steam afterwards.
cd /d "%~dp0.."
call scripts\find_python.bat || exit /b 1
"%PYEXE%" -m prism steam-panel disable
echo.
pause

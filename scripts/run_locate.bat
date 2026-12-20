@echo off
rem SPDX-License-Identifier: GPL-3.0-or-later
rem For making sets: finds a game's values from its known object layout.
rem   run_locate.bat <game>        the game's id: python -m prism tracker list
rem Saves what it finds into sets\<game>.json; a log goes to test-output\locate.log. Needs numpy.
cd /d "%~dp0.."
call scripts\find_python.bat || exit /b 1
if "%~1"=="" (
  echo Which game? Give its id, as python -m prism tracker list shows it.
  pause
  exit /b 1
)
"%PYEXE%" -c "import numpy" >nul 2>nul
if errorlevel 1 (
  echo This tool needs numpy. Installing it now ^(one time^)...
  "%PYEXE%" -m pip install --user numpy
)
"%PYEXE%" -m prism tracker locate %*
echo.
pause

@echo off
rem SPDX-License-Identifier: GPL-3.0-or-later
rem The set maker: a guided way to make an achievement set for a game you own.
rem Your sets are saved in Documents\Prism Achievers sets, never in this folder.
title Prism Achievers set maker
rem Stays in your own folder, so --check my_set.json works from anywhere.
set "PYTHONPATH=%~dp0.."
rem ...but no program or Python file lying in that folder is run by mistake.
set PYTHONSAFEPATH=1
set NoDefaultCurrentDirectoryInExePath=1
call "%~dp0find_python.bat" || exit /b 1
"%PYEXE%" -c "import numpy, PIL" >nul 2>nul
if errorlevel 1 (
  echo Installing what it needs ^(one time^)...
  "%PYEXE%" -m pip install --user numpy pillow
)
"%PYEXE%" -m prism make-set %*
echo.
pause

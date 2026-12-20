@echo off
rem SPDX-License-Identifier: GPL-3.0-or-later
rem Shows popups of each tier (Silver, Gold, Diamond, Master) and each rarity (Common to Ultra Rare), after 8 seconds.
cd /d "%~dp0.."
call scripts\find_python.bat || exit /b 1
"%PYEXE%" -c "import PIL" >nul 2>nul
if errorlevel 1 (
  echo Installing Pillow for the popups ^(one time^)...
  "%PYEXE%" -m pip install --user pillow
)
"%PYEXE%" -m prism popup --demo 8
echo.
pause

@echo off
rem SPDX-License-Identifier: GPL-3.0-or-later
rem Builds the app: dist\PrismAchievers\PrismAchievers.exe (no Python needed to run it), then its installer.
rem Run from anywhere: it works from the repository's top folder. The badges and sounds come from the
rem website's repository around this one (packaging\pack_assets.py); without them the build has neither.
cd /d "%~dp0.."
set PYTHONUTF8=1
set PY=
where py >nul 2>nul && set PY=py
if not defined PY where python >nul 2>nul && set PY=python
rem Pin one exact interpreter: "py script.py" can pick a different Python from the script's first line.
if defined PY for /f "delims=" %%i in ('%PY% -c "import sys; print(sys.executable)"') do set "PYEXE=%%i"
if not defined PYEXE (
  echo Python was not found. Install it from https://www.python.org/downloads/ then run this again.
  pause
  exit /b 1
)
echo Using Python: %PYEXE%
echo Installing the build tools ^(one time^)...
"%PYEXE%" -m pip install --user --upgrade pyinstaller pillow pystray websocket-client
rem The app gets small WebP copies of the badges (the project keeps full-size PNGs for the website).
"%PYEXE%" packaging\pack_assets.py
if errorlevel 1 (
  echo.
  echo Preparing the game sets failed: please send me the messages above.
  pause
  exit /b 1
)
rem The icon and the installer's pictures, drawn from the mark in brand.py (not kept in the repository).
"%PYEXE%" packaging\make_brand_assets.py
if errorlevel 1 (
  echo.
  echo Drawing the icon failed: please send me the messages above.
  pause
  exit /b 1
)
"%PYEXE%" packaging\make_version_file.py
"%PYEXE%" -m PyInstaller --noconfirm --clean --windowed --name PrismAchievers --icon assets\app.ico ^
  --version-file build\version_info.txt --paths . --add-data "assets\app.ico;." ^
  --add-data "build_assets\sets;sets" --add-data "build_assets\sounds;sounds" ^
  --add-data "prism\steam\panel.js;prism\steam" ^
  --add-data "prism\readers\trackmania_campaign.json;prism\readers" ^
  --collect-submodules prism --hidden-import pystray._win32 --exclude-module numpy ^
  --exclude-module PIL._avif --exclude-module PIL.AvifImagePlugin prism\__main__.py
if errorlevel 1 (
  echo.
  echo The build failed: please send me the messages above.
  pause
  exit /b 1
)
echo.
echo Built the app: %CD%\dist\PrismAchievers\PrismAchievers.exe
echo.
rem ---- the installer (Inno Setup) ----
call :find_iscc
if defined ISCC goto have_iscc
echo Installing Inno Setup ^(one time, free^) to build the installer...
winget install --id JRSoftware.InnoSetup -e --silent --accept-package-agreements --accept-source-agreements
call :find_iscc
if defined ISCC goto have_iscc
echo Couldn't find or install Inno Setup. Get it from https://jrsoftware.org/isdl.php and run this again.
pause
exit /b 1
:have_iscc
for /f "delims=" %%v in ('"%PYEXE%" -m prism --version') do set "APPVER=%%v"
"%ISCC%" /Q /DAppVersion=%APPVER% packaging\installer.iss
if errorlevel 1 (
  echo.
  echo The installer build failed: please send me the messages above.
  pause
  exit /b 1
)
echo.
echo Built the installer: %CD%\dist\PrismAchieversSetup-%APPVER%.exe
pause
exit /b 0

:find_iscc
set "ISCC="
set "PF86=%ProgramFiles(x86)%"
if exist "%PF86%\Inno Setup 6\ISCC.exe" set "ISCC=%PF86%\Inno Setup 6\ISCC.exe"
if exist "%ProgramFiles%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
exit /b 0

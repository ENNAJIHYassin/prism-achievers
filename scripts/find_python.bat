@echo off
rem SPDX-License-Identifier: GPL-3.0-or-later
rem Used by the other scripts: finds Python and sets PYEXE to one exact interpreter (with "call").
set PYTHONUTF8=1
set PY=
set PYEXE=
where py >nul 2>nul && set PY=py
if not defined PY where python >nul 2>nul && set PY=python
rem Pin one exact interpreter: "py" alone can pick a different Python each time.
if defined PY for /f "delims=" %%i in ('%PY% -c "import sys; print(sys.executable)"') do set "PYEXE=%%i"
if not defined PYEXE (
  echo Python was not found. Install it from https://www.python.org/downloads/ ^(tick "Add python.exe to PATH"^), then run this again.
  pause
  exit /b 1
)
echo Using Python: %PYEXE%
exit /b 0

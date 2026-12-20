@echo off
rem SPDX-License-Identifier: GPL-3.0-or-later
rem Tracks the demo game live (no real game needed) and saves everything to test-output\demo.log (UTF-8).
cd /d "%~dp0.."
call scripts\find_python.bat || exit /b 1
if not exist test-output mkdir test-output
"%PYEXE%" -m prism tracker reset demo >nul
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "[Console]::OutputEncoding = [Text.Encoding]::UTF8;" ^
  "$log = 'test-output\demo.log';" ^
  "Set-Content -Path $log -Value ('--- Windows demo run ' + (Get-Date -Format s)) -Encoding UTF8;" ^
  "function Run { param([string[]]$a) & '%PYEXE%' @a 2>&1 | ForEach-Object { $l = \"$_\"; $l; Add-Content -Path $log -Value $l -Encoding UTF8 } }" ^
  "Run '--version';" ^
  "Run '-m','prism','tracker','launch','demo','--','%PYEXE%','tools\demo_game.py';" ^
  "Run '-m','prism','tracker','status','demo'"
echo.
echo Done. Results saved to test-output\demo.log - you can close this window.
pause
